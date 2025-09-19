import collections
import copy
import random
import re
import shutil
import sys
import warnings

from deprecated import deprecated
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
import json
from loguru import logger
import os
import traceback
import time
import multiprocessing
from functools import partial
import argparse
from bs4 import XMLParsedAsHTMLWarning

from chrome_manager import ChromeProfileManager
from data_statistics import clean_and_statistics_metrics
from util.utils import (
    generate_url_hash, is_filtered_url,
    WEB_GROUNDING_DATA_TEMPLATE, WEB_TRAJECTORY_TEMPLATE, init_filter_tool, calculate_iou, extract_domain_name,
    RESOLUTIONS, DEVICE_PIXEL_RATIOS
)
from web_page_analyzer import WebPageAnalyzer

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)


class IndexException(Exception):
    """Exception raised when processing stops at a specific index and needs to resume"""

    def __init__(self, last_index, message=None):
        self.last_index = last_index
        self.message = message or f"Processing stopped at index {last_index}"
        super().__init__(self.message)


class ShortException(Exception):
    """Exception raised when a trajectory is too short"""

    def __init__(self, message):
        self.message = message
        super().__init__(self.message)


def setup_driver(driver_path, width=2560, height=1600, nogui=True, wait_timeout=10, dpr=1.5,
                 with_user_data=False, user_data_dir=None, profile_name=None):
    """
    Set up and configure Chrome WebDriver

    Args:
        driver_path: Path to ChromeDriver executable
        width: Window width in physical pixels
        height: Window height in physical pixels
        nogui: Whether to run in headless mode
        wait_timeout: Default wait timeout for WebDriver
        dpr: Device pixel ratio
        with_user_data: Whether to use a custom user data directory
        user_data_dir: Path to user data directory
        profile_name: Chrome profile name

    Returns:
        WebDriver: Configured Chrome WebDriver instance
    """
    start_time = time.time()
    if driver_path is None:
        from webdriver_manager.chrome import ChromeDriverManager
        service = Service(ChromeDriverManager().install())
    else:
        service = Service(executable_path=driver_path)

    chrome_options = Options()

    if nogui:
        chrome_options.add_argument('--headless=new')
    chrome_options.add_argument('--disable-gpu')
    chrome_options.add_argument('--no-sandbox')
    chrome_options.add_argument(f"--window-size={int(width // dpr)},{int(height // dpr)}")
    chrome_options.add_argument('--disable-logging')
    chrome_options.add_argument('--ignore-certificate-errors')

    # Set user profile to maintain login sessions and cookies
    if with_user_data:
        chrome_options.add_argument(f'--user-data-dir={user_data_dir}')
        chrome_options.add_argument(f'--profile-directory={profile_name}')
    else:
        user_data_dir = r"C:\Users\21109\AppData\Local\Google\Chrome\User Data_worker_0"
        chrome_options.add_argument(f'--user-data-dir={user_data_dir}')
        chrome_options.add_argument(f'--profile-directory=Profile 2')

    # Disable various caches
    chrome_options.add_argument('--disable-dev-shm-usage')
    chrome_options.add_argument('--disable-application-cache')
    chrome_options.add_argument('--media-cache-size=0')
    chrome_options.add_argument('--disk-cache-size=0')

    # Use UTF-8 encoding
    chrome_options.add_argument('--charset=utf-8')

    # Security and privacy settings
    prefs = {
        "download.prompt_for_download": False,
        "download.default_directory": "/dev/null",
        "download_restrictions": 3,
        "plugins.always_open_pdf_externally": True,
        "profile.default_content_setting_values.geolocation": 1,
        "profile.default_content_setting_values.notifications": 2,  # Disable notifications
        "profile.default_content_setting_values.media_stream_mic": 2,  # Disable microphone
        "profile.default_content_setting_values.media_stream_camera": 2,  # Disable camera
        "profile.default_content_setting_values.protocol_handlers": 2,  # Disable external protocols
        "protocol_handler.external": False,
        "credentials_enable_service": False,
        "profile.password_manager_enabled": False
    }
    chrome_options.add_experimental_option("prefs", prefs)

    # Reduce console output
    chrome_options.add_argument('--log-level=3')
    chrome_options.add_argument('--silent')

    # Allow geolocation access
    chrome_options.add_argument("--use-fake-ui-for-media-stream")

    # Set proxy if available in environment
    proxy = os.getenv("http_proxy") if os.getenv("http_proxy") is not None else os.getenv("https_proxy")
    if proxy:
        logger.info(f"Using proxy: {proxy}")
        chrome_options.add_argument("--proxy-server=" + proxy)

    # Allow specific ports
    chrome_options.add_argument('--explicitly-allowed-ports=6666,6667,6668,6669,6670,6671,6672,6673')

    driver = webdriver.Chrome(service=service, options=chrome_options)
    driver.implicitly_wait(wait_timeout)

    end_time = time.time()
    logger.info(f'Driver initialization time: {end_time - start_time} s')
    return driver


@deprecated
def process_a11y_tree(node):
    """
    Recursively parse accessibility tree, keeping only essential attributes

    Args:
        node: Accessibility tree node

    Returns:
        dict: Simplified node with essential attributes
    """
    role = node.get("role", {}).get("value", "")
    name = node.get("name", {}).get("value", "")
    print(f'Current node: {role} {name}')
    if node.get("ignored", False):
        return None

    simplified_node = {
        "name": name,
        "role": role,
    }

    children = []
    for child_node in node.get("children", []):
        print(f'child_node aaa:{child_node}')
        simplified_child_node = process_a11y_tree(child_node)
        if simplified_child_node:
            children.append(simplified_child_node)

    if len(children) != 0:
        simplified_node["children"] = children

    print(f'simplified node: {simplified_node}')
    return simplified_node


@deprecated
def build_a11y_tree(a11y_nodes):
    """
    Build an accessibility tree from a list of nodes

    Args:
        a11y_nodes: List of accessibility nodes

    Returns:
        dict: Root node of processed accessibility tree
    """
    node_map = {node["nodeId"]: node for node in a11y_nodes}
    root = None

    # Initialize empty children lists
    for _, node in node_map.items():
        node["children"] = []

    # Build tree structure
    for node_id, node in node_map.items():
        parent_id = node.get("parentId")
        if parent_id and parent_id in node_map:
            node_map[parent_id]["children"].append(node)
        else:
            root = node  # Node without parentId is root

    return process_a11y_tree(root)


def filter_elements(elements_info, recent_elements_queue, iou_threshold=0.8):
    """
    Apply filtering to elements and assign additional attributes

    Args:
        elements_info: List of element information dictionaries
        recent_elements_queue: Queue of recently interacted elements
        iou_threshold: Threshold for considering elements as identical

    Notes:
        Sets 'deprecated' and 'focusable' attributes based on filtering logic.
        The hierarchy is: active -> focusable -> not deprecated
    """
    for idx, elem_info in enumerate(elements_info):
        text, bbox = elem_info.get("innerContent", ""), elem_info.get("bbox", (0, 0, 0, 0))

        if not elem_info['active']:
            elem_info['deprecated'] = True
            elem_info['focusable'] = False
        else:
            already_seen = any(
                past_elem.get("innerContent", "") == text and
                calculate_iou(past_elem["bbox"], bbox) > iou_threshold
                for past_elements in recent_elements_queue
                for past_elem in past_elements
            )
            elem_info['deprecated'] = already_seen or not elem_info['clickable']  # Already seen or not clickable
            elem_info['focusable'] = not already_seen


def filter_type_element(clickable_elements_info, clickable_elements):
    """
    Filter elements to keep only input and textarea elements

    Args:
        clickable_elements_info: List of clickable element info dictionaries
        clickable_elements: List of clickable WebElement objects

    Returns:
        tuple: (filtered_clickable_elements_info, filtered_clickable_elements)
    """
    filtered_indexes = [i for i, ele_info in enumerate(clickable_elements_info) if
                        ele_info['tag'] in ['input', 'textarea']]
    filtered_clickable_elements_info = [clickable_elements_info[i] for i in range(len(clickable_elements_info)) if
                                        i in filtered_indexes]
    filtered_clickable_elements = [clickable_elements[i] for i in range(len(clickable_elements_info)) if
                                   i in filtered_indexes]
    return filtered_clickable_elements_info, filtered_clickable_elements


def get_next_trajectory_number(root_dir):
    """
    Get the next trajectory number and total count

    Args:
        root_dir: Root directory containing trajectory folders

    Returns:
        tuple: (next_trajectory_number, total_trajectories)
    """
    existing_numbers = []

    if os.path.exists(root_dir):
        for folder in os.listdir(root_dir):
            match = re.search(r'trajectory_(\d+)$', folder)  # Match 'trajectory_number' format
            if match:
                existing_numbers.append(int(match.group(1)))

    next_trajectory_number = max(existing_numbers, default=0) + 1
    return next_trajectory_number, len(os.listdir(root_dir))


def process_single_url_with_random_walk(driver, url, root_dir, draw=False, wait_timeout=10,
                                        max_depth=10, traj_per_url=10, action_prob=None, spam_words=None):
    """
    Process a single URL with random walk to generate interaction trajectories

    Args:
        driver: WebDriver instance
        url: URL to process
        root_dir: Directory to save results
        draw: Whether to draw bounding boxes on screenshots
        wait_timeout: Timeout for page loading
        max_depth: Maximum depth/steps per trajectory
        traj_per_url: Number of trajectories to generate per URL
        action_prob: Dictionary of action probabilities
        spam_words: List of words to filter out
    """
    # Get current trajectory count
    cur_traj_label_num, cur_traj_num = get_next_trajectory_number(root_dir)
    trajectory_folder = None

    for it in range(cur_traj_num, traj_per_url):
        start_time = time.time()
        trajectory_folder_name = f"trajectory_{cur_traj_label_num + it}"
        img_dir = os.path.join(root_dir, trajectory_folder_name, "img")
        element_dir = os.path.join(root_dir, trajectory_folder_name, "objects")
        xml_dir = os.path.join(root_dir, trajectory_folder_name, "xml")
        a11y_tree_dir = os.path.join(root_dir, trajectory_folder_name, "a11y_tree")
        os.makedirs(img_dir, exist_ok=True)
        os.makedirs(element_dir, exist_ok=True)
        os.makedirs(xml_dir, exist_ok=True)

        # Randomly select device settings
        cur_dpr = random.choices(DEVICE_PIXEL_RATIOS['ratios'], weights=DEVICE_PIXEL_RATIOS['weights'])[0]
        cur_width, cur_height = random.choices(RESOLUTIONS['resolutions'], weights=RESOLUTIONS['weights'])[0]

        analyzer = WebPageAnalyzer(url, driver, img_dir, element_dir, xml_dir, a11y_tree_dir, wait_timeout,
                                   spam_words, dpr=cur_dpr, window_width=cur_width, window_height=cur_height)

        grounding_data_per_trajectory = copy.deepcopy(WEB_GROUNDING_DATA_TEMPLATE)
        grounding_data_per_trajectory['url'] = url

        try:
            trajectory_folder = os.path.join(root_dir, trajectory_folder_name)
            analyzer.load_page(analyzer.origin_url)
            recent_elements_queue = collections.deque(maxlen=1)

            # Record initial URL opening action
            open_url_data_per_observation = {**copy.deepcopy(WEB_TRAJECTORY_TEMPLATE),
                                             'action': [f"open_url(url='{url}')"]}
            grounding_data_per_trajectory['trajectory'].append(open_url_data_per_observation)

            for depth in range(max_depth):  # Loop through trajectory steps
                step_start_time = time.time()

                analyzer.clear_handles()
                grounding_data_per_observation = copy.deepcopy(WEB_TRAJECTORY_TEMPLATE)

                # Move mouse to video element if present
                analyzer.find_and_move_to_video_element()

                analyzer.save_screenshot("tmp_1.png")

                # MHTML capture (simplified)
                mhtml_source = {"data": ""}

                # Analyze page elements
                all_elements_info, all_elements = analyzer.analyze()

                # Clean element backgrounds
                analyzer.clean_background(all_elements_info)

                # Filter elements based on recent interactions
                filter_elements(all_elements_info, recent_elements_queue)

                # Save current elements for future filtering
                recent_elements_queue.append(all_elements_info)

                # Prepare to execute an action
                img_save_name = f"step_{depth}.png"
                click_prob = action_prob['left_click'] + action_prob['double_click'] + action_prob['right_click']
                scroll_prob = action_prob['scroll_up'] + action_prob['scroll_down']

                # Select action type based on probabilities
                action_type = random.choices(["click", "scroll", "type"], weights=[click_prob, scroll_prob, 0])[0]

                # Execute selected action
                if action_type == 'click':
                    clickable_elements_collection = [
                        {"element_info": el_info, "element": el, "index": i}
                        for i, (el_info, el) in enumerate(zip(all_elements_info, all_elements))
                        if el_info.get('clickable') and not el_info.get('deprecated') and el_info.get('active')
                    ]
                    action_info = analyzer.execute_click_action(clickable_elements_collection, action_prob,
                                                                img_save_name)
                elif action_type == 'scroll':
                    action_info = analyzer.execute_scroll_action(action_prob, img_save_name)
                else:
                    action_info = None

                # Process screenshots
                width, height = analyzer.move_screenshot("tmp_1.png", img_save_name)

                if draw:
                    analyzer.draw_screenshot_all(img_save_name, all_elements_info)

                # Handle termination or final step
                if action_info is None or depth == max_depth - 1:
                    action_info = {
                        'action': ["terminate(status='success')"],
                        'observation': analyzer.screenshot_path(img_save_name),
                        'reference_idx': -1
                    }

                analyzer.del_screenshot("tmp_2.png")

                # Save element data and update trajectory
                objects_path = analyzer.save_object(all_elements_info, f"step_{depth}.json")
                grounding_data_per_observation['observation'] = os.path.relpath(action_info['observation'],
                                                                                trajectory_folder)
                grounding_data_per_observation['action'] = action_info['action']
                grounding_data_per_observation['reference_idx'] = action_info['reference_idx']
                grounding_data_per_observation['width'], grounding_data_per_observation['height'] = width, height
                grounding_data_per_observation['objects'] = os.path.relpath(objects_path, trajectory_folder)
                grounding_data_per_trajectory['trajectory'].append(grounding_data_per_observation)

                step_end_time = time.time()
                logger.info(f"Step: {depth} completed in {step_end_time - step_start_time}s!")

                # Break if action resulted in termination
                if action_info['reference_idx'] == -1:
                    break

            end_time = time.time()

            # Save trajectory if it has enough steps
            if len(grounding_data_per_trajectory['trajectory']) > 3:
                logger.info(
                    f'Trajectory collected successfully. {url} processed {it + 1}/{traj_per_url} trajectories, with {len(grounding_data_per_trajectory["trajectory"])} steps, in {end_time - start_time}s, saved to {trajectory_folder}.'
                )
                with open(os.path.join(trajectory_folder, "trajectory.json"), "w", encoding="utf-8") as f:
                    json.dump(grounding_data_per_trajectory, f, ensure_ascii=False, indent=4)
            else:
                raise ShortException(
                    f"Trajectory too short (only {len(grounding_data_per_trajectory['trajectory'])} steps including URL opening)")

        # Handle timeout errors - stop processing this URL
        except TimeoutError:
            logger.error(f"Timeout loading {url} for trajectory {it + 1}/{traj_per_url}.")
            shutil.rmtree(trajectory_folder)
            return

        # Handle short trajectories - continue with next trajectory
        except ShortException as e:
            logger.error(f"Error processing {url} for trajectory {it + 1}/{traj_per_url}. Error: {str(e)}")
            shutil.rmtree(trajectory_folder)

        # Other exceptions are propagated to caller
        except Exception:
            shutil.rmtree(trajectory_folder)
            raise Exception


def process_url_list(url_list, driver_path, window_width, window_height,
                     no_gui, wait_timeout, root_dir, max_depth=10, traj_per_url=10,
                     log='log.txt', action_prob=None, draw=False, dpr=1.5,
                     with_user_data=False, spam_words_path=None, base_user_data_dir=None,
                     profile_name=None, worker_id=None, last_index=0):
    """
    Process a list of URLs with a single worker

    Args:
        url_list: List of URLs to process
        driver_path: Path to ChromeDriver
        window_width: Window width
        window_height: Window height
        no_gui: Whether to run headless
        wait_timeout: Wait timeout
        root_dir: Root directory for saving data
        max_depth: Maximum steps per trajectory
        traj_per_url: Number of trajectories per URL
        log: Log file path
        action_prob: Action probabilities
        draw: Whether to draw bounding boxes
        dpr: Device pixel ratio
        with_user_data: Whether to use custom user data
        spam_words_path: Path to spam words file
        base_user_data_dir: Base user data directory
        profile_name: Chrome profile name
        worker_id: Worker ID for multiprocessing
        last_index: Index to resume from
    """
    import sys, os
    from loguru import logger
    from functools import partial

    # Load spam words if provided
    if spam_words_path:
        with open(spam_words_path, 'r', encoding='utf-8') as f:
            spam_words = set(f.read().splitlines())
    else:
        spam_words = None

    # Setup Chrome profile for worker
    worker_user_data_dir = None
    if with_user_data:
        profile_manager = ChromeProfileManager(base_user_data_dir, worker_id)
        worker_user_data_dir = profile_manager.setup_worker_profile()
        logger.info(f"Worker {worker_id} using profile: {worker_user_data_dir}")

    # Create partial function for driver setup
    setup_driver_func = partial(
        setup_driver, driver_path=driver_path, width=window_width,
        height=window_height, nogui=no_gui, wait_timeout=wait_timeout,
        dpr=dpr, with_user_data=with_user_data, user_data_dir=worker_user_data_dir,
        profile_name=profile_name
    )

    current_index = last_index
    driver = None
    try:
        driver = setup_driver_func()

        total = len(url_list)
        logger.info(f'Starting processing of {total} URL(s) from index {last_index}')
        for i in range(last_index, total):
            url = url_list[i]
            current_index = i  # Update current index

            if not is_filtered_url(url):
                url_folder_name = url.get("name")
                url_root_dir = os.path.join(root_dir, url_folder_name)
                os.makedirs(url_root_dir, exist_ok=True)

                process_single_url_with_random_walk(
                    driver, url.get("url"), url_root_dir, draw=draw,
                    wait_timeout=wait_timeout, max_depth=max_depth,
                    traj_per_url=traj_per_url, action_prob=action_prob,
                    spam_words=spam_words
                )

            logger.info(f'URL processed: {i + 1}/{total}')

    except Exception as e:
        logger.error(f"❌ Abnormal exit at index {current_index}: {e}")
        raise IndexException(last_index)  # Return the last processed index

    finally:
        try:
            if driver:
                driver.quit()
        except Exception:
            pass


def filter_unprocessed_urls(root_dir, url_list):
    """
    Filter out already processed URLs

    Args:
        root_dir: Root directory containing processed data
        url_list: List of URLs to filter

    Returns:
        list: Unprocessed URLs
    """
    logger.info(f"Starting URL filtering, total URLs: {len(url_list)}!")
    processed_hashes = set()

    if os.path.exists(root_dir):
        for folder_name in os.listdir(root_dir):
            if os.path.isdir(os.path.join(root_dir, folder_name)):
                hash_prefix = folder_name.split("_")[0]
                processed_hashes.add(hash_prefix)

    unprocessed_urls = []
    for url in url_list:
        url_hash = generate_url_hash(url)
        if url_hash not in processed_hashes:
            unprocessed_urls.append(url)
    logger.info(f"URL filtering complete, unprocessed URLs: {len(unprocessed_urls)}!")
    return unprocessed_urls


def partition_files(url_list, rank, world_size):
    """
    Partition URLs among workers

    Args:
        url_list: List of URLs
        rank: Current worker rank
        world_size: Total number of workers

    Returns:
        list: URLs assigned to this worker
    """
    return [f for i, f in enumerate(url_list) if i % world_size == rank]


def unpack_args_and_run(func, args):
    """
    Run function with unpacked arguments and handle exceptions

    Args:
        func: Function to run
        args: Arguments dictionary
    """
    logger.add(sys.stdout, format="{time} | {level} | {process} | {message}", enqueue=True)
    while True:
        try:
            func(**args)
            break  # Successfully completed, exit loop
        except IndexException as ie:
            logger.warning(f"⚠️ IndexException caught, restarting from last_index={ie.last_index}.")
            args["last_index"] = ie.last_index  # Update args for retry
        except Exception as e:
            error_handler = logger.add("error.txt", format="{time} | {level} | {process} | {message}", enqueue=True)
            logger.error(
                f"❌ Non-IndexException error! Process {multiprocessing.current_process().pid}, error: {e}\n{traceback.format_exc()}"
            )
            logger.remove(error_handler)
            break  # Unrecoverable error, exit loop


def multiprocess(func, args_list):
    """
    Run function with multiple processes

    Args:
        func: Function to run
        args_list: List of argument dictionaries for each process
    """
    pool = multiprocessing.Pool(processes=len(args_list))
    pool.map(partial(unpack_args_and_run, func), args_list)
    pool.close()  # Close multiprocessing pool
    pool.join()  # Wait for all processes to finish
    logger.info("All workers have finished!")


def process_url_list_multi_workers(args):
    """
    Process URL list with multiple workers

    Args:
        args: Command-line arguments

    Returns:
        float: Total processing time
    """
    with open(args.url_list_path, 'r') as f:
        url_list = json.load(f)
    random.shuffle(url_list)

    # Create partial function with common arguments
    process_func = partial(
        process_url_list,
        driver_path=args.driver_path,
        window_width=args.window_width,
        window_height=args.window_height,
        no_gui=not args.with_gui,
        wait_timeout=args.wait_timeout,
        root_dir=args.root_dir,
        max_depth=args.max_depth,
        traj_per_url=args.traj_per_url,
        log=args.log,
        action_prob=args.action_prob,
        draw=args.draw,
        dpr=args.dpr,
        with_user_data=args.with_user_data,
        spam_words_path=args.spam_words_path,
        base_user_data_dir=args.user_data_dir,
        profile_name=args.profile_name
    )

    # Limit URLs if specified
    if args.max_url is not None:
        url_list = url_list[:args.max_url]

    # Ensure URLs have proper format
    for i, url in enumerate(url_list):
        if isinstance(url, str):
            url_list[i] = {"url": url, "name": extract_domain_name(url)}
        elif isinstance(url, dict) and "name" not in url:
            url_list[i] = {"url": url.get("url"), "name": extract_domain_name(url.get("url"))}
        else:
            raise Exception("Unsupported URL format!")

    # Start processing
    start_time = time.time()
    if args.num_worker > 1:
        workers_args = []
        for i in range(args.num_worker):
            partition = partition_files(url_list, i, args.num_worker)
            worker_args = {
                'url_list': partition,
                'worker_id': i
            }
            workers_args.append(worker_args)

        multiprocess(process_func, workers_args)
    elif args.num_worker == 1:
        process_func(url_list)

    end_time = time.time()
    return end_time - start_time


def statistics_metrics(root_dir):
    """
    Calculate and display statistics for collected trajectories

    Args:
        root_dir: Root directory containing trajectory data
    """
    if not os.path.exists(root_dir):
        return

    sub_dirs = [d for d in os.listdir(root_dir) if os.path.isdir(os.path.join(root_dir, d))]
    total_trajectories = len(sub_dirs)
    total_steps = 0

    for sub_dir in sub_dirs:
        traj_file = os.path.join(root_dir, sub_dir, "trajectory.json")
        if os.path.exists(traj_file):
            with open(traj_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                num_trajectories = len(data.get("trajectory", []))
                total_steps += num_trajectories

    if total_trajectories != 0:
        logger.info(f"Total trajectories: {total_trajectories}, total steps: {total_steps}, "
                    f"average steps per trajectory: {total_steps / total_trajectories}")


def parse_args():
    """
    Parse command-line arguments

    Returns:
        Namespace: Parsed arguments
    """
    parser = argparse.ArgumentParser(description="Web URL to Trajectory Data Collector")
    # Path management
    parser.add_argument('--url_list_path', type=str, help="File containing URL list",
                        default='url_folder/demo_url.json')
    parser.add_argument('--url_filter_list_path', type=str, help="File containing filtered URL list",
                        default='url_folder/filter_url.json')
    parser.add_argument('--spam_words_path', type=str, help="File containing spam words",
                        default="url_folder/spam_word_less.txt")
    parser.add_argument('--log', type=str, help="Log file path", default="log.txt")
    parser.add_argument('--root_dir', type=str, help="Root directory for saved data", default='./web_data_3')
    # Resource management
    parser.add_argument("--num_worker", type=int, default=1, help="Number of worker processes")
    parser.add_argument("--draw", help='Draw bounding boxes in screenshots', action='store_true')
    # Driver configuration
    parser.add_argument('--driver_path', type=str, help="Path to Chrome WebDriver",
                        default='./chromedriver/chromedriver_windows_133.exe')
    parser.add_argument("--window_width", type=int, help="Chrome window width", default=2560)
    parser.add_argument("--window_height", type=int, help="Chrome window height", default=1600)
    parser.add_argument("--with_gui", help="Run with GUI", action='store_true')
    parser.add_argument("--with_user_data", help="Use user data (cookies, storage)", action='store_true')
    parser.add_argument('--user_data_dir', type=str, help="User data directory",
                        default=r'C:\Users\21109\AppData\Local\Google\Chrome\User Data')
    parser.add_argument('--profile_name', type=str, help="Chrome profile name", default=r'Profile 2')

    parser.add_argument("--dpr", help="Device pixel ratio", default=1.5)
    parser.add_argument("--wait_timeout", help="Page loading timeout", type=int, default=10)
    # Collection settings
    parser.add_argument("--traj_per_url", type=int, help="Trajectories per URL", default=2)
    parser.add_argument("--max_url", type=int, help="Maximum URLs to process", default=100)
    parser.add_argument("--max_depth", type=int, help="Maximum trajectory depth", default=20)
    parser.add_argument("--action_prob", type=json.loads, help="Action probability weights",
                        default='{"left_click": 1, "right_click": 0, "double_click": 0, "scroll_down": 0.2, "scroll_up": 0.1, "type": 0}')
    args = parser.parse_args()

    # Initialize log file
    with open(args.log, "w") as f:
        f.write("")
    logger.add(sys.stdout, format="{time} | {level} | {process} | {message}", enqueue=True)
    logger.info(f'Args: {args}')

    # Initialize URL filter
    init_filter_tool(args.url_filter_list_path)

    # Handle special driver path
    if args.driver_path.lower().strip() == "none":
        args.driver_path = None

    return args


def main():
    """Main entry point for the URL trajectory collection process"""
    args = parse_args()
    clean_and_statistics_metrics(args.root_dir)
    process_url_list_multi_workers(args)
    clean_and_statistics_metrics(args.root_dir)


if __name__ == '__main__':
    main()