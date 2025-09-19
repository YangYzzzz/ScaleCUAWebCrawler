import random
import re
import shutil

import cv2
from langdetect import detect_langs
from deprecated import deprecated
from pyexpat.errors import messages
from selenium.common import StaleElementReferenceException
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.action_chains import ActionChains
from PIL import Image, ImageDraw
import json
from loguru import logger
import os
from selenium.common.exceptions import TimeoutException, NoSuchElementException, \
    InvalidSelectorException, WebDriverException
import traceback
import time

from urllib3.exceptions import MaxRetryError, ReadTimeoutError
from bs4 import BeautifulSoup

from util.js import find_clickable_elements_js_code, find_video_elements_js_code, find_all_elements_js_code
from util.utils import (
    generate_url_hash, can_be_filtered, save_filtered_url_with_lock, is_white_screenshot, screenshot_no_change,
    is_uniform_color, NO_CLICKABLE_TEXT
)


class WebPageAnalyzer:
    def __init__(self,
                 origin_url,
                 driver,
                 img_dir,
                 element_dir,
                 xml_dir,
                 a11y_tree_dir,
                 wait_timeout,
                 spam_words,
                 dpr,
                 window_height,
                 window_width):
        """
        Initialize the WebPageAnalyzer for capturing web page interactions

        Args:
            origin_url: URL to be analyzed
            driver: Selenium WebDriver instance
            img_dir: Directory to save screenshots
            element_dir: Directory to save element info
            xml_dir: Directory to save HTML/XML data
            a11y_tree_dir: Directory to save accessibility tree data
            wait_timeout: Timeout for waiting operations
            spam_words: List of words to filter out
            dpr: Device Pixel Ratio
            window_height: Physical window height
            window_width: Physical window width
        """
        self.origin_url = origin_url
        self.img_dir = img_dir
        self.element_dir = element_dir
        self.a11y_tree_dir = a11y_tree_dir
        self.xml_dir = xml_dir
        self.driver = driver
        self.wait_timeout = wait_timeout
        self.spam_words = spam_words
        self.dpr = dpr

        # Set logical dimensions
        try:
            self.overwrite_driver_setting(inner_css_width=int(window_width // dpr),
                                          inner_css_height=int(window_height // dpr), dpr=dpr)
            self.inner_css_width = self.driver.execute_script("return window.innerWidth")
            self.inner_css_height = self.driver.execute_script("return window.innerHeight")
        except Exception as e:
            raise e

        self.css_y_scroll_offset = 0
        self.css_total_height = 0

    def overwrite_driver_setting(self, inner_css_width, inner_css_height, dpr):
        """
        Override WebDriver viewport settings

        Args:
            inner_css_width: CSS width to set
            inner_css_height: CSS height to set
            dpr: Device pixel ratio
        """
        try:
            # Set viewport size using CSS dimensions
            self.driver.execute_cdp_cmd('Emulation.setDeviceMetricsOverride', {
                'width': inner_css_width,
                'height': inner_css_height,
                'deviceScaleFactor': dpr,
                'mobile': False
            })
            time.sleep(1)

        except Exception as e:
            raise e

    def load_page(self, url):
        """
        Load the webpage with retry mechanism

        Args:
            url: URL to load

        Raises:
            TimeoutError: If page loading exceeds maximum retries
        """
        max_retries = 3
        retries = 0
        while retries < max_retries:
            try:
                start_time = time.time()
                self.driver.get(url)  # Load the page

                # Wait for page to load until some element (like a div) appears
                WebDriverWait(self.driver, self.wait_timeout).until(
                    EC.presence_of_element_located((By.XPATH, "//div"))
                )
                time.sleep(2)

                # Get page offset and total height
                self.css_y_scroll_offset = self.driver.execute_script("return window.scrollY;")
                self.css_total_height = self.driver.execute_script("return document.body.scrollHeight;")

                end_time = time.time()
                logger.info(
                    f"{url} loaded in {end_time - start_time:.2f} seconds, "
                    f"current y-offset: {self.css_y_scroll_offset}, total height: {self.css_total_height}"
                )
                return  # Page loaded successfully, exit loop

            except TimeoutException:
                logger.warning(f"Timed out loading {url}, retrying ({retries + 1}/{max_retries})...")

            retries += 1
            time.sleep(2)

        save_filtered_url_with_lock(url)
        raise TimeoutError

    @deprecated
    def has_cursor_pointer(self, element):
        """
        Check if element has cursor:pointer style

        Args:
            element: WebElement to check

        Returns:
            bool: True if cursor is pointer
        """
        cursor = self.driver.execute_script("return window.getComputedStyle(arguments[0]).cursor;", element)
        return cursor == "pointer"

    def has_click_event(self, element):
        """
        Check if element has click event listeners

        Args:
            element: WebElement to check

        Returns:
            bool: True if element has click events
        """
        events = self.driver.execute_script("""
            return (window.getEventListeners ? window.getEventListeners(arguments[0]) : {});
        """, element)
        return 'click' in events

    def has_hover_event(self, element):
        """
        Check if element has mouseover event listeners

        Args:
            element: WebElement to check

        Returns:
            bool: True if element has mouseover events
        """
        events = self.driver.execute_script("""
            return (window.getEventListeners ? window.getEventListeners(arguments[0]) : {});
        """, element)
        return 'mouseover' in events

    def find_all_clickable_elements_with_input_element(self):
        """
        Find all potentially clickable elements including input elements

        Returns:
            list: WebElements that can be clicked
        """
        return self.driver.find_elements(By.XPATH, "//a | //button | //input[@type='submit'] "
                                                   "| //*[@onclick] | //div[@role='button'] |"
                                                   " //span[@role='button'] | //input[not(@type) or @type!='hidden'] | //textarea")

    def find_all_clickable_elements(self):
        """
        Find all potentially clickable elements

        Returns:
            list: WebElements that can be clicked
        """
        clickable_elements = self.driver.find_elements(By.XPATH, "//a | //button | //select | //iframe | //video"
                                                                 "| //input | //iframe"
                                                                 "| //*[@onclick]"
                                                                 "| //textarea")

        all_div_spans = self.driver.find_elements(By.XPATH, "//div | //span | //li")
        clickable_divs = []
        for div_span in all_div_spans:
            try:
                if self.has_click_event(div_span):
                    clickable_divs.append(div_span)
            except StaleElementReferenceException as e:
                continue
        return clickable_divs + clickable_elements

    def find_and_move_to_video_element(self):
        """
        Find video elements and move mouse to the first one
        """
        results = self.driver.execute_script(find_video_elements_js_code)
        if isinstance(results, list) and len(results) > 0:
            logger.info(
                f'Found {len(results)} video elements. Moving mouse to first video at {results[0].get_attribute("src")}')
            video_element = results[0]
            actions = ActionChains(self.driver)
            actions.move_to_element(video_element).perform()

    def find_all_clickable_elements_gpt_4v_act(self):
        """
        Find all clickable elements using GPT-4V-Act approach

        Returns:
            tuple: (clickable_elements_info, clickable_elements)
        """
        try:
            results = self.driver.execute_script(find_clickable_elements_js_code)
            if results is None:
                return [], []

            return results['filteredClickableElementsInfo'], results['filteredClickableElements']

        except Exception as e:
            import traceback
            traceback.print_exc()
            return [], []  # Return empty lists instead of None to avoid unpacking errors

    def find_all_elements(self):
        """
        Find all elements and distinguish clickable from non-clickable

        Returns:
            tuple: (all_elements_info, all_elements)
        """
        try:
            results = self.driver.execute_script(find_all_elements_js_code)
            if results is None:
                return [], []

            return results['allElementsInfo'], results['allElements']

        except Exception as e:
            import traceback
            traceback.print_exc()
            print(f'Error occurred')
            return [], []  # Return empty lists instead of None to avoid unpacking errors

    def is_child_element_js(self, parent, child):
        """
        Check if child is contained within parent element

        Args:
            parent: Parent WebElement
            child: Child WebElement

        Returns:
            bool: True if child is contained within parent
        """
        js = "return arguments[0].contains(arguments[1]);"
        return self.driver.execute_script(js, parent, child)

    def is_top_element(self, element, viewport_left_top_css_x, viewport_left_top_css_y):
        """
        Check if element is the topmost element at its center point

        Args:
            element: WebElement to check
            viewport_left_top_css_x: X coordinate of viewport left top
            viewport_left_top_css_y: Y coordinate of viewport left top

        Returns:
            bool: True if element is topmost at its center
        """
        try:
            # Get element at device pixel coordinates
            js = "return document.elementFromPoint(arguments[0], arguments[1]);"
            center_x = viewport_left_top_css_x + element.size['width'] // 2
            center_y = viewport_left_top_css_y + element.size['height'] // 2
            top_element = self.driver.execute_script(js, center_x, center_y)

            if top_element is None:
                return False

            element_text = self.get_element_text(element)
            top_element_text = self.get_element_text(top_element)
            # Consider element as topmost if it's the same as or parent of the element at its center point
            # or if they share the same text content
            if (element == top_element or self.is_child_element_js(element, top_element) or
                    (top_element_text != "" and (
                            element_text == top_element_text or top_element_text in element_text))):
                return True

            return False
        except Exception as e:
            print(f'{e} occurred')
            raise

    @deprecated
    def extract_dom_tree(self, element, depth=2):
        """
        Extract DOM tree structure up to specified depth with current element as leaf

        Args:
            element: Leaf WebElement
            depth: How many levels up to extract

        Returns:
            dict: DOM tree structure
        """
        name = element.text.strip() if element.text is not None or element.text != '' else element.get_attribute(
            "value")

        cur_dom_tree = {
            "tag": element.tag_name,
            "text": element.text.strip()
        }
        for _ in range(depth):
            try:
                if element.tag_name.lower() == "html":
                    break
                parent_element = element.find_element(By.XPATH, "..")
                cur_dom_tree = {
                    "tag": parent_element.tag_name,
                    "text": parent_element.text.strip() if element.text is not None and element.text != '' else element.get_attribute(
                        "value"),
                    "children": cur_dom_tree
                }
                element = parent_element
            except  (NoSuchElementException, InvalidSelectorException):
                break
        return {
            "text": name,
            "structure": cur_dom_tree
        }

    def get_element_text(self, element):
        """
        Get element text content, falling back to value attribute if needed

        Args:
            element: WebElement to extract text from

        Returns:
            str: Normalized text content
        """
        text = element.text
        if text is None or text == '':
            text = element.get_attribute("value")
            if text is None:
                text = ''
        return re.sub(r'\s{2,}', ' ', text.strip())

    def process_all_elements(self):
        """
        Process all elements and scale coordinates based on DPR

        Returns:
            tuple: (all_elements_info, all_elements)
        """
        all_elements_info, all_elements = self.find_all_elements()

        # Scale coordinate properties by DPR
        all_elements_info = [{**ele_info, "bbox": [coord * self.dpr for coord in ele_info['bbox']]} for ele_info in
                             all_elements_info]
        return all_elements_info, all_elements

    def analyze(self):
        """
        Analyze the web page to extract all elements

        Returns:
            tuple: (all_elements_info, all_elements)
        """
        return self.process_all_elements()

    def execute_scroll_action(self, action_prob, img_save_name, amount=0.8):
        """
        Execute scrolling action

        Args:
            action_prob: Probability dict for different actions
            img_save_name: Filename for saving the screenshot
            amount: Scroll amount as proportion of viewport height

        Returns:
            dict: Action info or None if scroll was ineffective
        """
        try:
            # Calculate scrollable distance
            can_scroll_up = self.css_y_scroll_offset > 0

            # Randomly choose scroll direction
            scroll_direction = random.choices(["scroll_down", "scroll_up"],
                                              weights=[action_prob['scroll_down'], action_prob['scroll_up']])[0]
            if scroll_direction == "scroll_up" and not can_scroll_up:
                scroll_direction = "scroll_down"

            # Execute scrolling - distance can be randomized
            action = ActionChains(self.driver)
            scroll_distance = int(self.inner_css_height * amount)

            action.scroll_by_amount(0,
                                    scroll_distance if scroll_direction == "scroll_down" else -scroll_distance).perform()

            cur_css_y_scroll_offset = self.driver.execute_script("return window.scrollY;")
            actually_scroll_distance = abs(cur_css_y_scroll_offset - self.css_y_scroll_offset)
            self.css_y_scroll_offset = cur_css_y_scroll_offset

            # Wait for scroll to complete
            WebDriverWait(self.driver, self.wait_timeout).until(
                EC.presence_of_element_located((By.XPATH, "//div"))
            )
            time.sleep(2)

            # Capture post-scroll screenshot
            self.save_screenshot("tmp_2.png")

            # Filter invalid scrolls
            if is_white_screenshot(self.screenshot_path("tmp_2.png")) or screenshot_no_change(
                    self.screenshot_path("tmp_2.png"), self.screenshot_path("tmp_1.png")):
                return None

            # Return scroll action info
            return {
                'action': [
                    f"swipe(direction='{'up' if scroll_direction == 'scroll_down' else 'down'}', amount={amount})"],
                'observation': self.screenshot_path(img_save_name),
                'reference_idx': None
            }

        except Exception as e:
            logger.error(f"Error during scroll: {e}")
            traceback.print_exc()
            return None

    def can_filter_with_language_and_spam_word(self, confidence_threshold=0.35, detect_spam_word=True):
        """
        Check if page should be filtered based on language and spam words

        Args:
            confidence_threshold: Minimum confidence for language detection
            detect_spam_word: Whether to check for spam words

        Returns:
            bool: True if page should be filtered
        """
        try:
            page_source = self.driver.page_source
            soup = BeautifulSoup(page_source, "html.parser")

            html_tag = soup.find("html")
            if html_tag and html_tag.get("lang"):
                lang = html_tag["lang"].lower()
                if lang in ['zh', 'en']:
                    return False

            text = re.sub(r'\s{2,}', ' ', soup.get_text().strip())[:2000]  # Get first 2000 chars of page

            # Check for harmful keywords
            if detect_spam_word and self.spam_words and any(word in text for word in self.spam_words):
                logger.info(f'Harmful keywords detected, filtering page')
                return True

            if len(text) > 50:  # Only detect language if there's enough text to avoid false positives
                detected_langs = detect_langs(text)
                zh_confidence = sum(lang.prob for lang in detected_langs if lang.lang.startswith("zh"))
                en_confidence = sum(lang.prob for lang in detected_langs if lang.lang.startswith("en"))
                total_confidence = zh_confidence + en_confidence
                if total_confidence >= confidence_threshold:
                    return False
                else:
                    logger.info(f'Non Chinese/English page detected, confidence: {total_confidence}, filtering')
                    return True
        except Exception as e:
            return True  # If error occurs, filter the page as a precaution

        return True  # Default to filtering the page

    # TODO: Handle typing operations - requires GPT-4O to generate content
    def execute_type_action(self, type_elements_info, type_elements):
        pass

    def execute_click_action(self, clickable_elements_collection, action_prob, img_save_name):
        """
        Execute click action on a randomly selected clickable element

        Args:
            clickable_elements_collection: Collection of clickable elements
            action_prob: Probability dict for different actions
            img_save_name: Filename for saving the screenshot

        Returns:
            dict: Action info or None if click was ineffective
        """
        if len(clickable_elements_collection) == 0:
            print(f'No clickable elements found')
            return None

        tried_indices = set()  # Track attempted indices
        while len(tried_indices) < len(clickable_elements_collection):
            random_index = random.randint(0,
                                          len(clickable_elements_collection) - 1)  # Randomly select a clickable element
            clickable_element_info, clickable_element = clickable_elements_collection[random_index]['element_info'], \
            clickable_elements_collection[random_index]['element']

            # Skip if element has been tried or contains text we shouldn't click
            if random_index in tried_indices or any(
                    t in clickable_element_info.get("textContent", "").lower() for t in NO_CLICKABLE_TEXT):
                tried_indices.add(random_index)
                continue
            else:
                tried_indices.add(random_index)

            try:
                original_windows = self.driver.window_handles

                # Calculate click coordinates
                bbox = clickable_element_info['bbox']
                center_x, center_y = (bbox[0] + bbox[2]) // 2, (bbox[1] + bbox[3]) // 2

                # Randomly select click type
                click_type = random.choices(
                    ["left_click", "double_click", "right_click"],
                    weights=[action_prob['left_click'], action_prob['double_click'], action_prob['right_click']]
                )[0]

                # Execute different types of clicks
                actions = ActionChains(self.driver)
                pyautogui_action = None
                logger.info(f'Clicking {clickable_element_info}')
                if click_type == "left_click":
                    actions.move_to_element(clickable_element).click().perform()
                    pyautogui_action = f'click(x={int(center_x)}, y={int(center_y)})'
                elif click_type == "double_click":
                    actions.move_to_element(clickable_element).double_click().perform()
                    pyautogui_action = f'doubleClick(x={int(center_x)}, y={int(center_y)})'
                elif click_type == "right_click":
                    actions.move_to_element(clickable_element).context_click().perform()
                    pyautogui_action = f'rightClick(x={int(center_x)}, y={int(center_y)})'

                # Wait for page to load
                time.sleep(self.wait_timeout / 2)
                try:
                    WebDriverWait(self.driver, self.wait_timeout).until(
                        EC.presence_of_element_located((By.XPATH, "//div"))
                    )
                except TimeoutException:
                    return None

                # Handle new window if opened
                new_windows = self.driver.window_handles
                if len(new_windows) > len(original_windows):
                    new_window = [window for window in new_windows if window not in original_windows][0]
                    self.driver.switch_to.window(new_window)
                    self.overwrite_driver_setting(inner_css_width=self.inner_css_width,
                                                  inner_css_height=self.inner_css_height, dpr=self.dpr)

                # Capture post-click screenshot
                self.save_screenshot("tmp_2.png")

                # Check if the click had any effect
                if screenshot_no_change(self.screenshot_path("tmp_2.png"), self.screenshot_path("tmp_1.png")):
                    continue

                # Filter invalid clicks: 1. White screen 2. Non-Chinese/English content or harmful content
                if is_white_screenshot(self.screenshot_path("tmp_2.png")):
                    logger.info("Current page is blank or non Chinese/English, stopping collection")
                    return None

                # Update scroll offset after click
                self.css_y_scroll_offset = self.driver.execute_script("return window.scrollY;")

                return {
                    'action': [pyautogui_action],
                    'observation': self.screenshot_path(img_save_name),
                    'reference_idx': clickable_elements_collection[random_index]['index']
                }

            except Exception as e:
                logger.error(f"Error during click: {e}")
                traceback.print_exc()
                return None

        return None

    def clean_background(self, elements_info):
        """
        Clean element backgrounds using approximate binary search approach

        Args:
            elements_info: List of element info dictionaries
        """
        start_time = time.time()
        img = cv2.imread(os.path.join(self.img_dir, "tmp_1.png"))
        for i, el_info in enumerate(elements_info):
            el_info['originBbox'] = [coord for coord in el_info['bbox']]

            # Remove uniform color elements
            if el_info['active'] and is_uniform_color(img, *el_info['bbox']):
                el_info['active'] = False

            if not el_info.get("textContent") or el_info.get('active') is False:
                continue

            max_attempts = 10

            # Clean from right to left
            attempts = 0
            while attempts < max_attempts:
                left, top, right, bottom = el_info['bbox']
                if right - left < 20:
                    break

                new_right = right - (right - left) * 0.4
                if is_uniform_color(img, int(new_right), int(top), int(right), int(bottom)):
                    el_info['bbox'] = [left, top, new_right, bottom]
                else:
                    break

                attempts += 1

            # Clean from left to right
            attempts = 0
            while attempts < max_attempts:
                left, top, right, bottom = el_info['bbox']

                if bottom - top > 300 or right - left < 20:
                    break

                new_left = left + (right - left) * 0.4
                if is_uniform_color(img, int(left), int(top), int(new_left), int(bottom)):
                    el_info['bbox'] = [new_left, top, right, bottom]
                else:
                    break

                attempts += 1

        end_time = time.time()
        logger.info(f'Processed {len(elements_info)} elements in {end_time - start_time}s')

    def save_screenshot(self, img_save_name):
        """
        Save screenshot to the designated directory

        Args:
            img_save_name: Filename for the screenshot
        """
        self.driver.save_screenshot(os.path.join(self.img_dir, img_save_name))

    def del_screenshot(self, img_save_name):
        """
        Delete screenshot file

        Args:
            img_save_name: Filename to delete
        """
        try:
            os.remove(os.path.join(self.img_dir, img_save_name))
        except FileNotFoundError:
            pass

    def move_screenshot(self, before_name, after_name):
        """
        Rename/move screenshot file

        Args:
            before_name: Original filename
            after_name: New filename

        Returns:
            tuple: Image dimensions (width, height)
        """
        shutil.move(os.path.join(self.img_dir, before_name), os.path.join(self.img_dir, after_name))
        with Image.open(os.path.join(self.img_dir, after_name)) as img:
            return img.size

    def screenshot_path(self, img_name):
        """
        Get full path to a screenshot

        Args:
            img_name: Screenshot filename

        Returns:
            str: Full path to screenshot
        """
        return os.path.join(self.img_dir, img_name)

    def draw_screenshot(self, img_name, draw_info):
        """
        Draw bounding box and identifier on a screenshot

        Args:
            img_name: Screenshot filename
            draw_info: Element info to draw
        """
        bbox = draw_info['bbox']
        x_min, y_min, x_max, y_max = bbox
        center_x = (x_min + x_max) // 2
        center_y = (y_min + y_max) // 2
        image = Image.open(os.path.join(self.img_dir, img_name))
        draw = ImageDraw.Draw(image)
        draw.rectangle(bbox, outline=(255, 0, 0), width=2)
        # Mark center point
        radius = 10  # Circle radius
        draw.ellipse((center_x - radius, center_y - radius, center_x + radius, center_y + radius), fill=(255, 0, 0))

        # Mark ID
        text = str(draw_info["id"])
        text_position = (x_min, y_min - 15)  # Just above the top-left corner
        draw.text(text_position, text, fill=(255, 0, 0))

        image.save(os.path.join(self.img_dir, img_name[:-4] + "_draw.png"))
        image.close()

    def draw_screenshot_all(self, img_name, all_elements_infos):
        """
        Draw all elements on a screenshot with different colors for different types

        Args:
            img_name: Screenshot filename
            all_elements_infos: List of all element info dictionaries
        """
        image = Image.open(os.path.join(self.img_dir, img_name))
        draw = ImageDraw.Draw(image)
        clickable_infos = [el_info for el_info in all_elements_infos if
                           el_info.get('clickable') and el_info.get('active')]
        non_clickable_infos = [el_info for el_info in all_elements_infos if
                               not el_info.get('clickable') and el_info.get('active')]
        filtered_infos = [el_info for el_info in all_elements_infos if not el_info.get('active')]

        # Draw clickable elements in red
        for draw_info in clickable_infos:
            bbox = draw_info['bbox']
            draw.rectangle(bbox, outline=(255, 0, 0), width=2)
            text = str(draw_info["id"]) + draw_info['attribute']
            text_position = (bbox[0], bbox[1] - 10)
            draw.text(text_position, text, fill=(255, 0, 0))

        # Draw non-clickable elements in green
        for draw_info in non_clickable_infos:
            bbox = draw_info['bbox']
            draw.rectangle(bbox, outline=(0, 255, 0), width=1)
            text = str(draw_info["id"]) + draw_info['attribute']
            text_position = (bbox[0], bbox[1] - 10)
            draw.text(text_position, text, fill=(0, 255, 0))

        # Draw filtered elements in blue
        for draw_info in filtered_infos:
            bbox = draw_info['bbox']
            draw.rectangle(bbox, outline=(0, 0, 255), width=1)
            text = str(draw_info["id"]) + draw_info['attribute']
            text_position = (bbox[0], bbox[1] - 10)
            draw.text(text_position, text, fill=(0, 0, 255))

        image.save(os.path.join(self.img_dir, img_name[:-4] + "_draw_all.png"))
        image.close()

        # Create focusable vs non-focusable visualization
        image = Image.open(os.path.join(self.img_dir, img_name))
        draw = ImageDraw.Draw(image)
        focusable_infos = [el_info for el_info in all_elements_infos if el_info.get('focusable')]
        no_focusable_infos = [el_info for el_info in all_elements_infos if not el_info.get('focusable')]

        for draw_info in focusable_infos:
            bbox = draw_info['bbox']
            draw.rectangle(bbox, outline=(255, 0, 0), width=2)
            text = str(draw_info["id"]) + draw_info['attribute']
            text_position = (bbox[0], bbox[1] - 10)
            draw.text(text_position, text, fill=(255, 0, 0))

        for draw_info in no_focusable_infos:
            bbox = draw_info['bbox']
            draw.rectangle(bbox, outline=(0, 255, 0), width=1)
            text = str(draw_info["id"]) + draw_info['attribute']
            text_position = (bbox[0], bbox[1] - 10)
            draw.text(text_position, text, fill=(0, 255, 0))

        image.save(os.path.join(self.img_dir, img_name[:-4] + "_draw_focusable.png"))
        image.close()

        # Create deprecated vs non-deprecated visualization
        image = Image.open(os.path.join(self.img_dir, img_name))
        draw = ImageDraw.Draw(image)
        deprecated_infos = [el_info for el_info in all_elements_infos if el_info.get('deprecated')]
        no_deprecated_infos = [el_info for el_info in all_elements_infos if not el_info.get('deprecated')]

        for draw_info in no_deprecated_infos:
            bbox = draw_info['bbox']
            draw.rectangle(bbox, outline=(255, 0, 0), width=2)
            text = str(draw_info["id"]) + draw_info['attribute']
            text_position = (bbox[0], bbox[1] - 10)
            draw.text(text_position, text, fill=(255, 0, 0))

        for draw_info in deprecated_infos:
            bbox = draw_info['bbox']
            draw.rectangle(bbox, outline=(0, 255, 0), width=1)
            text = str(draw_info["id"]) + draw_info['attribute']
            text_position = (bbox[0], bbox[1] - 10)
            draw.text(text_position, text, fill=(0, 255, 0))

        image.save(os.path.join(self.img_dir, img_name[:-4] + "_draw_deprecated.png"))
        image.close()

    def save_html(self, html_source, html_save_name):
        """
        Save HTML source to file

        Args:
            html_source: HTML content
            html_save_name: Filename to save as

        Returns:
            str: Path to saved HTML file
        """
        html_path = os.path.join(self.xml_dir, html_save_name)
        with open(html_path, "w", newline='') as f:
            f.write(html_source)
        return html_path

    def save_mhtml(self, mhtml_source, mhtml_save_name):
        """
        Save MHTML source to file

        Args:
            mhtml_source: MHTML content
            mhtml_save_name: Filename to save as

        Returns:
            str: Path to saved MHTML file
        """
        mhtml_path = os.path.join(self.xml_dir, mhtml_save_name)
        with open(mhtml_path, 'w', encoding="utf-8") as f:
            f.write(mhtml_source['data'])
        return mhtml_path

    def save_object(self, all_elements_info, object_save_name):
        """
        Save element information to JSON file

        Args:
            all_elements_info: Element information to save
            object_save_name: Filename to save as

        Returns:
            str: Path to saved JSON file
        """
        object_path = os.path.join(self.element_dir, object_save_name)
        with open(object_path, "w", encoding="utf-8") as f:
            json.dump(all_elements_info, f, indent=4, ensure_ascii=False)
        return object_path

    def save_a11y_tree(self, a11y_tree_data, a11y_tree_save_name):
        """
        Save accessibility tree data to JSON file

        Args:
            a11y_tree_data: Accessibility tree data
            a11y_tree_save_name: Filename to save as

        Returns:
            str: Path to saved JSON file
        """
        a11y_tree_path = os.path.join(self.a11y_tree_dir, a11y_tree_save_name)
        with open(a11y_tree_path, "w", encoding="utf-8") as f:
            json.dump(a11y_tree_data, f, indent=4, ensure_ascii=False)
        return a11y_tree_path

    def clear_handles(self):
        """
        Close all browser windows except the current one
        """
        current_handle = self.driver.current_window_handle  # Get current window handle
        all_handles = self.driver.window_handles  # Get all window handles
        if len(all_handles) <= 1:
            return

        for handle in all_handles:
            if handle != current_handle:
                self.driver.switch_to.window(handle)  # Switch to window to close
                self.driver.close()  # Close window

        remaining_handles = self.driver.window_handles
        if remaining_handles:
            self.driver.switch_to.window(remaining_handles[0])  # Switch back to first remaining window
        else:
            logger.error("All windows closed, can't switch to main window!")