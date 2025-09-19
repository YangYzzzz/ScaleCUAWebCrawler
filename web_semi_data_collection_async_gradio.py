import argparse
import asyncio
import re
import copy
from datetime import datetime
import io
import json
import os
import shutil
import time
import traceback
from threading import Thread, Lock

import gradio as gr
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from playwright.async_api import async_playwright
import atexit

from tqdm import tqdm

from util.utils import generate_unique_folder, WEB_TRAJECTORY_TEMPLATE, WEB_GROUNDING_DATA_TEMPLATE, \
    PLAYWRIGHT_KEY_MAPPING, extract_domain_name, helper_content
from util.webarena_auto_login import get_website_storage_state

session_workers = {}

USE_STORAGE = os.getenv("USE_STORAGE") if os.getenv("USE_STORAGE") is not None else 0
print(f'USE_STORAGE: {USE_STORAGE}')


class AsyncPlaywrightWorker:
    def __init__(self, root_dir, session_id, width=2560, height=1600, dpr=1.5, default_timeout=20000):
        self.playwright = None
        self.browser = None
        self.context = None
        self.page = None
        self.current_clickable_elements_info = None
        self.mutex = Lock()  # For thread synchronization

        self.trajectory_dir = None
        self.img_dir = None
        self.object_dir = None
        self.trajectory_data_per_trajectory = None

        self.step_num = 0
        self.default_timeout = default_timeout

        self._page_ready = True
        self._page_switch_in_progress = False

        # Variables for storing and passing messages
        self.last_log_message = ""
        self.last_screenshot = None

        user_root_dir = os.path.join(root_dir, str(session_id))
        os.makedirs(user_root_dir, exist_ok=True)
        self.root_dir = user_root_dir
        self.width, self.height, self.dpr = width, height, dpr
        self.css_height, self.css_width = int(height // dpr), int(width // dpr)

        # Async event loop
        self.loop = asyncio.new_event_loop()

        # Hard-coded user data directory
        self.user_data_dir = r"C:\Users\21109\AppData\Local\Google\Chrome\User Data"

        global USE_STORAGE
        # Get WebArena login information
        try:
            self.storage_state = get_website_storage_state(['gitlab', 'reddit', 'shopping', 'shopping_admin'])
            # self.storage_state = get_website_storage_state(['shopping'])
        except Exception:
            self.storage_state = None

    async def _reset_browser_async(self):
        """Asynchronously launch headless browser"""
        try:
            if self.page:
                await self.page.close()
                self.page = None
            if self.context:
                await self.context.close()
                self.context = None

            if self.playwright is None:
                self.playwright = await async_playwright().start()

            proxy = os.getenv("WEB_PROXY") if os.getenv("WEB_PROXY") is not None else os.getenv("HTTP_PROXY")
            proxy_settings = {"server": proxy} if proxy else None

            global USE_STORAGE
            if int(USE_STORAGE) != 1:
                if self.browser is None:
                    browser_args = [
                        '--disable-gpu', '--no-sandbox', '--disable-dev-shm-usage', '--disable-logging',
                        '--ignore-certificate-errors', '--disable-application-cache',
                        '--media-cache-size=0', '--disk-cache-size=0', '--log-level=3', '--silent',
                        '--allow-running-insecure-content',
                        '--disable-web-security',
                        f"--explicitly-allowed-ports={','.join(str(i) for i in range(6660, 6672))}" + ",10000"]

                    self.browser = await self.playwright.chromium.launch(
                        headless=False,
                        args=browser_args,
                        proxy=proxy_settings
                    )

                # Use regular context (without user data)
                self.context = await self.browser.new_context(
                    viewport={"width": self.css_width, "height": self.css_height},
                    device_scale_factor=self.dpr,
                    is_mobile=False,
                    user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36",
                    locale='zh-CN',
                    java_script_enabled=True,
                    storage_state=self.storage_state
                )
            else:
                browser_args = [
                    '--disable-gpu', '--no-sandbox', '--disable-dev-shm-usage', '--disable-logging',
                    '--ignore-certificate-errors', '--disable-application-cache',
                    '--media-cache-size=0', '--disk-cache-size=0', '--log-level=3', '--silent',
                    '--allow-running-insecure-content',
                    '--disable-web-security',
                    f"--explicitly-allowed-ports={','.join(str(i) for i in range(6660, 6673))}"]

                os.system(f'attrib +R "{self.user_data_dir}" /S /D')

                print(f'Browser args: {browser_args}')
                self.context = await self.playwright.chromium.launch_persistent_context(
                    headless=True,
                    channel='chrome',  # Don't use default chromium
                    args=browser_args,
                    proxy=proxy_settings,
                    user_data_dir=self.user_data_dir,
                    viewport={"width": self.css_width, "height": self.css_height},
                    device_scale_factor=self.dpr,
                    is_mobile=False,
                    user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36",
                    locale='zh-CN',
                    java_script_enabled=True
                )

            self.context.set_default_timeout(self.default_timeout)

            self.page = await self.context.new_page()

            # Set up page listeners
            await self.setup_global_page_listener()
            # Set up dialog interceptor handling
            await self.setup_dialog_interceptor()

            # If there's an active trajectory being collected during reset, delete all folders
            if self.trajectory_dir is not None:
                shutil.rmtree(self.trajectory_dir)
            self.trajectory_data_per_trajectory = None

            self.last_log_message = "Browser launched"
            return True, "Browser launched"
        except Exception as e:
            self.last_log_message = f"Failed to launch browser: {str(e)}"
            print(traceback.print_exc())
            return False, self.last_log_message

    def reset_browser(self):
        """Synchronous interface to call async browser reset"""
        return asyncio.run_coroutine_threadsafe(self._reset_browser_async(), self.loop).result()

    async def setup_dialog_interceptor(self):
        """Set up dialog interceptor to replace native popups with DOM popups"""
        if not self.page:
            return

        # Create a new dialog intercept handler
        async def intercept_dialog(dialog):
            try:
                # Immediately handle native dialog - accept all dialogs by default
                dialog_type = dialog.type
                dialog_message = dialog.message
                dialog_default_value = dialog.default_value if dialog_type == 'prompt' else ''

                # Immediately handle native dialog
                if dialog_type == "prompt":
                    await dialog.accept(dialog_default_value)
                else:
                    await dialog.accept()

                # Record dialog information
                dialog_id = f"mock-dialog-{int(time.time() * 1000)}"

                # Inject mock dialog into DOM
                await self.page.evaluate("""
                ({ type, message, defaultValue, dialogId }) => {
                    // Clean up existing mock popups
                    const existingMock = document.getElementById('mock-dialog-container');
                    if (existingMock) existingMock.remove();

                    // Create container
                    const container = document.createElement('div');
                    container.id = 'mock-dialog-container';
                    container.style = `
                        position: fixed;
                        top: 0;
                        left: 0;
                        right: 0;
                        bottom: 0;
                        display: flex;
                        align-items: center;
                        justify-content: center;
                        z-index: 99999;
                        font-family: system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
                    `;

                    // Create overlay
                    const overlay = document.createElement('div');
                    overlay.style = `
                        position: absolute;
                        top: 0;
                        left: 0;
                        right: 0;
                        bottom: 0;
                        background: rgba(0, 0, 0, 0.5);
                        z-index: 1;
                    `;

                    // Create dialog
                    const dialog = document.createElement('div');
                    dialog.id = dialogId;
                    dialog.style = `
                        background: white;
                        border-radius: 8px;
                        box-shadow: 0 4px 23px 0 rgba(0, 0, 0, 0.2);
                        padding: 20px;
                        min-width: 320px;
                        max-width: 90vw;
                        position: relative;
                        z-index: 2;
                        overflow: hidden;
                    `;

                    // Message text
                    const messageElement = document.createElement('div');
                    messageElement.style = `
                        margin-bottom: 20px;
                        font-size: 14px;
                        color: #333;
                        line-height: 1.5;
                        word-break: break-word;
                    `;
                    messageElement.textContent = message;

                    // Button container
                    const buttonsContainer = document.createElement('div');
                    buttonsContainer.style = `
                        display: flex;
                        justify-content: flex-end;
                        gap: 10px;
                    `;

                    let inputElement = null;
                    if (type === 'prompt') {
                        // Add input field
                        inputElement = document.createElement('input');
                        inputElement.type = 'text';
                        inputElement.value = defaultValue || '';
                        inputElement.style = `
                            width: 100%;
                            padding: 10px;
                            border: 1px solid #ddd;
                            border-radius: 4px;
                            margin-bottom: 15px;
                            font-size: 14px;
                        `;
                    }

                    // OK button
                    const okButton = document.createElement('button');
                    okButton.className = 'ok-button';
                    okButton.textContent = '确定';
                    okButton.style = `
                        padding: 8px 16px;
                        background: #0d6efd;
                        border: none;
                        border-radius: 4px;
                        cursor: pointer;
                        font-size: 14px;
                        color: white;
                    `;
                    okButton.addEventListener('mouseover', () => {
                        okButton.style.background = '#0b5ed7';
                    });
                    okButton.addEventListener('mouseout', () => {
                        okButton.style.background = '#0d6efd';
                    });
                    okButton.addEventListener('click', () => {
                        // Close mock dialog
                        container.remove();
                    });
                    buttonsContainer.appendChild(okButton);

                    // Add elements to dialog
                    dialog.appendChild(messageElement);
                    if (inputElement) {
                        dialog.appendChild(inputElement);
                    }
                    dialog.appendChild(buttonsContainer);

                    // Add all elements to container
                    container.appendChild(overlay);
                    container.appendChild(dialog);

                    // Add to document
                    document.body.appendChild(container);

                    // Support ESC key and background click to close
                    const handleKeyDown = (e) => {
                        if (e.key === 'Escape') {
                            container.remove();
                            document.removeEventListener('keydown', handleKeyDown);
                        }
                    };
                    document.addEventListener('keydown', handleKeyDown);

                    // Close on background click
                    overlay.addEventListener('click', () => {
                        container.remove();
                    });
                }
                """, {"type": dialog_type, "message": dialog_message, "defaultValue": dialog_default_value,
                      "dialogId": dialog_id})

                # Log dialog information
                print(f"Dialog intercepted and handled: {dialog_type} - {dialog_message}")

            except Exception as e:
                print(f"Error handling dialog: {str(e)}")
                # If error occurs during processing, try to close the dialog
                try:
                    await dialog.dismiss()
                except:
                    pass

        # Register dialog listener
        self.page.on("dialog", intercept_dialog)

    async def setup_global_page_listener(self):
        """Set up global page listener"""
        self._page_ready = True
        self._page_switch_in_progress = False

        async def _handle_new_page(page):
            try:
                print(f'Preparing to handle new page')
                self._page_switch_in_progress = True
                self._page_ready = False
                print(f'Preparing to handle new page (locked)')
                self.page = page

                # Wait for page to load
                await self.page.wait_for_load_state("domcontentloaded")
                await self.page.wait_for_load_state("networkidle")
                await self.setup_dialog_interceptor()

                self._page_ready = True
            except Exception as e:
                print(f"Error during page processing: {e}")
                self._page_ready = True
            finally:
                self._page_switch_in_progress = False

        # Add page listener
        self.context.on("page", _handle_new_page)

    async def wait_for_page_ready(self, timeout=30):
        """Wait for page to be ready"""
        start_time = time.time()
        while self._page_switch_in_progress or not self._page_ready:
            if time.time() - start_time > timeout:
                return False
            await asyncio.sleep(0.1)
        await asyncio.sleep(0.2)
        return True

    def create_traj_folder(self, url):
        """Create trajectory folder"""
        url_name = extract_domain_name(url)
        url_folder_name = generate_unique_folder(url_name)
        self.trajectory_dir = os.path.join(self.root_dir, url_folder_name)
        img_dir = os.path.join(self.root_dir, url_folder_name, "img")
        object_dir = os.path.join(self.root_dir, url_folder_name, "objects")
        self.img_dir = img_dir
        self.object_dir = object_dir
        os.makedirs(img_dir, exist_ok=True)
        os.makedirs(object_dir, exist_ok=True)

    async def _start_collect_browser_async(self, url, query):
        """Asynchronously start collection process"""
        try:
            if query == "":
                raise Exception("Query cannot be empty")
            self.step_num = 0
            self.create_traj_folder(url)
            self.trajectory_data_per_trajectory = copy.deepcopy(WEB_GROUNDING_DATA_TEMPLATE)
            self.trajectory_data_per_trajectory['query'] = query
            # Set initial open_url
            trajectory_data_start_observation = copy.deepcopy(WEB_TRAJECTORY_TEMPLATE)
            trajectory_data_start_observation['action'] = [{
                "name": "open_url",
                "parameters": {
                    "url": url
                }
            }]
            self.trajectory_data_per_trajectory['trajectory'].append(trajectory_data_start_observation)

            await self.page.goto(url, wait_until="domcontentloaded")
            await self.page.wait_for_load_state("networkidle")
            await self._do_one_step_in_summary_async()

            self.last_log_message = "Browser locked, collection started"
            # Get and save screenshot
            screenshot = await self._get_annotated_screenshot_async()
            self.last_screenshot = screenshot

            return True, "Browser locked, collection started", screenshot
        except Exception as e:
            self.last_log_message = f"Failed to lock browser: {str(e)}"
            print(traceback.print_exc())
            return False, self.last_log_message, None
        finally:
            os.system(f'attrib -R "{self.user_data_dir}" /S /D')

    def start_collect_browser(self, url, query):
        """Synchronous interface to start collection"""
        return asyncio.run_coroutine_threadsafe(self._start_collect_browser_async(url, query), self.loop).result()

    async def _end_collect_browser_async(self):
        """Asynchronously end collection process"""
        if not self.page:
            self.last_log_message = "Browser not started"
            return False, "Browser not started", None

        try:
            # When trajectory length is greater than 2, save the trajectory
            if len(self.trajectory_data_per_trajectory['trajectory']) >= 2:
                with open(os.path.join(self.trajectory_dir, "trajectory.json"), "w", encoding="utf-8") as f:
                    json.dump(self.trajectory_data_per_trajectory, f, ensure_ascii=False, indent=4)
            self.trajectory_dir = None  # Reset to None
            self.trajectory_data_per_trajectory = None
            await self._reset_browser_async()  # Reset playwright
            self.last_log_message = "Trajectory collection successful, browser unlocked"
            return True, "Trajectory collection successful, browser unlocked", self.last_screenshot
        except Exception as e:
            self.last_log_message = f"Failed to unlock browser: {str(e)}"
            print(traceback.print_exc())
            return False, self.last_log_message, None

    def end_collect_browser(self):
        """Synchronous interface to end collection"""
        return asyncio.run_coroutine_threadsafe(self._end_collect_browser_async(), self.loop).result()

    async def _find_all_clickable_elements_async(self):
        """Asynchronously get all clickable elements"""
        if not self.page:
            return []

        while not self._page_ready:
            await self.page.wait_for_timeout(1000)

        print(f'Preparing to find clickable elements')
        try:
            self.current_clickable_elements_info = await self.page.evaluate("""
                (() => {
                    function getElementText(element) {
                        if (!element) return {};

                        let textMap = {
                            textContent: element.textContent,
                            innerText: element.innerText,
                            value: element.value,
                            placeholder: element.placeholder,
                            alt: element.alt,
                            title: element.title,
                            ariaLabel: element.getAttribute("aria-label"),
                            dataTooltip: element.getAttribute("data-tooltip"),
                            dataTitleNoTooltip: element.getAttribute("data-title-no-tooltip"),
                            dataDescription: element.getAttribute("data-description"),
                            ariaDescription: element.getAttribute("aria-description"),
                            dataBsOriginalTitle: element.getAttribute("data-bs-original-title")
                        };

                        // Filter out `null`, `undefined` and empty strings, and remove extra spaces
                        let filteredTextMap = Object.fromEntries(
                            Object.entries(textMap)
                                .filter(([_, text]) => text && text.trim()) // Filter non-empty text
                                .map(([key, text]) => [key, text.trim().replace(/\\s{2,}/g, " ")]) // Remove extra spaces
                        );

                        return filteredTextMap;
                    }

                    // Determine if element is too small or outside boundaries
                    function isValid(element) {
                        const rect = element.getBoundingClientRect();
                        // Check size and visibility
                        const isVisible = rect.width > 5 && rect.height > 5 && 
                                          rect.top >= 0 && rect.left >= 0 &&
                                          rect.bottom <= window.innerHeight && rect.right <= window.innerWidth;
                        if (!isVisible) {
                            return false;
                        }

                        // Check CSS hiding styles
                        const style = window.getComputedStyle(element);
                        if (style.display === "none" || style.visibility === "hidden" || element.hasAttribute("disabled") || style.opacity === "0") {
                            return false;
                        }

                        return true;
                    }

                    // Determine if element is obscured
                    function isActive(element) {
                        const rect = element.getBoundingClientRect();
                        const centerX = rect.left + rect.width / 2;
                        const centerY = rect.top + rect.height / 2;
                        const topElement = document.elementFromPoint(centerX, centerY);

                        if (isFatherOrSameElement(topElement, element)) {
                           return true;
                        }
                        return false;
                    }

                    function getPointerElements() {
                        let allElements = Array.from(document.querySelectorAll('*'));

                        return allElements.filter(element => {
                            try {
                                let hasPointer = window.getComputedStyle(element).cursor === "pointer";
                                let canClickFlag = isValid(element);
                                return hasPointer && canClickFlag;
                            } catch (error) {
                                return false;
                            }
                        });
                    }

                    function getClickableEvidenceElements() {
                        let allElements = Array.from(document.querySelectorAll('*'));

                        return allElements.filter(element => {
                            try {
                                let tagName = element.tagName.toLowerCase();
                                let roleAttr = element.getAttribute("role");

                                let hasClickableEvidence = (
                                    ["a", "button", "select", "textarea", "option", "input", "video"].includes(tagName) ||
                                    element.hasAttribute("onclick") ||
                                    element.hasAttribute("ondblclick") ||
                                    (roleAttr && ["button", "option", "tab"].includes(roleAttr.toLowerCase()))
                                );

                                let canClickFlag = isValid(element);
                                return hasClickableEvidence && canClickFlag;
                            } catch (error) {
                                return false;
                            }
                        });
                    }

                    // Get the largest pointer elements, avoid attribute propagation
                    function filterTopLevelElements(elements) {
                        return elements.filter(element => 
                            !elements.some(other => other !== element && other.contains(element))
                        );
                    }

                    // Determine if element A is a child or the same as element B
                    function isFatherOrSameElement(element, fatherElement) {
                        if (!element || !fatherElement) return false;

                        let simpleElementText = element.textContent || "";
                        let simpleFatherElementText = fatherElement.textContent || ""; 
                        if (
                            fatherElement === element || fatherElement.contains(element) 
                            || (simpleElementText !== "" && (simpleFatherElementText == simpleElementText || simpleFatherElementText.includes(simpleElementText)))
                        ) {
                            return true;
                        }
                        return false;
                    }

                    function findClickableElements() {
                        try {
                            // 1. Get all clickable elements
                            let clickableElements = getClickableEvidenceElements();

                            // 2. Get pointer style elements and filter
                            let pointerElements = getPointerElements();
                            pointerElements = filterTopLevelElements(pointerElements);

                            // 3. Filter pointer elements based on current clickable elements
                            pointerElements = pointerElements.filter(pointerElement => 
                                !clickableElements.some(
                                    clickableElement => isFatherOrSameElement(pointerElement, clickableElement) 
                                        || isFatherOrSameElement(clickableElement, pointerElement) 
                                )
                            );
                            clickableElements = [...clickableElements, ...pointerElements];

                            // Process clickable element information
                            let curIndex = 0;
                            let clickableElementsInfo = [];

                            clickableElements.forEach((element) => {
                                try {
                                    const rect = element.getBoundingClientRect();
                                    let elementText = getElementText(element); // Dictionary form
                                    let tagName = element.tagName.toLowerCase();
                                    let attribute = tagName === "button" ? "button" : (tagName === "a" ? "hyperlink" : "other");
                                    if (isActive(element)) {
                                        let elementInfo = {
                                            id: curIndex,
                                            type: element.getAttribute("type"),
                                            bbox: [rect.left, rect.top, rect.right, rect.bottom],
                                            tag: tagName,
                                            clickable: true,
                                            focusable: true,
                                            attribute: attribute,
                                            active: true,
                                            deprecated: false
                                        };

                                        // Merge text information
                                        Object.assign(elementInfo, elementText);
                                        clickableElementsInfo.push(elementInfo);
                                        curIndex++;
                                    }
                                } catch (error) {
                                    console.error("Error processing clickable element:", error);
                                }
                            });

                            return clickableElementsInfo;
                        } catch (error) {
                            console.error("Error in findClickableElements:", error);
                            return [];
                        }
                    }

                    return findClickableElements();
                })();
            """)
        except Exception as e:
            print(f"Failed to find clickable elements: {e}")
            return []

    def find_all_clickable_elements(self):
        """Synchronous interface to get all clickable elements"""
        return asyncio.run_coroutine_threadsafe(self._find_all_clickable_elements_async(), self.loop).result()

    async def _do_one_step_in_summary_async(self):
        """Asynchronous unified logic for each collection step"""
        # Get clickable elements
        await self._find_all_clickable_elements_async()

    def do_one_step_in_summary(self):
        """Synchronous interface to execute each collection step"""
        return asyncio.run_coroutine_threadsafe(self._do_one_step_in_summary_async(), self.loop).result()

    async def _get_element_type_at_coords_async(self, x, y):
        """Get the type of element at the specified coordinates"""
        try:
            element_type = await self.page.evaluate("""
            ({x, y}) => {
                const element = document.elementFromPoint(x, y);
                if (!element) return 'none';

                // Check if it's a select element
                if (element.tagName.toLowerCase() === 'select') {
                    return 'select';
                }

                // Check if it's an option element
                if (element.tagName.toLowerCase() === 'option') {
                    return 'option';
                }

                return element.tagName.toLowerCase();
            }
            """, {"x": x, "y": y})
            return element_type
        except Exception as e:
            print(f"Failed to get element type: {e}")
            return 'unknown'

    async def _reset_parent_select_size_async(self, x, y):
        """Get the coordinates of the parent select element containing the option element at the specified coordinates"""
        try:
            parent_coord = await self.page.evaluate("""
            ({x, y}) => {
                // Get element at coordinates
                const element = document.elementFromPoint(x, y);
                if (!element) return null;

                // Get the select element through parent nodes
                let selectElement = null;
                if (!selectElement) {
                    let parent = element.parentNode;
                    while (parent) {
                        if (parent.tagName && parent.tagName.toLowerCase() === 'select') {
                            selectElement = parent;
                            break;
                        }
                        parent = parent.parentNode;
                    }
                }

                selectElement.size = selectElement._originalSize || 1;
            }
            """, {"x": x, "y": y})

            return parent_coord
        except Exception as e:
            print(f"Failed to get parent select element coordinates: {e}")
            return None

    async def _execute_action_async(self, action, element_id, content="", low_level_instruction_input=""):
        """Asynchronously execute operation"""
        if not self.page:
            self.last_log_message = "Browser not started or not locked"
            return False, "Browser not started or not locked", None, None

        try:
            # Two scenarios:
            # 1. Element ID form
            element_info, center_x, center_y = None, None, None

            # Process ID first
            if action in ["success", "fail"]:
                element_id = -1
            else:
                if element_id.isdigit():
                    element_id = int(element_id)

                    for elem in self.current_clickable_elements_info:
                        if str(elem['id']) == str(element_id):
                            element_info = elem
                            break

                    if ('click' in action.lower() or action == "moveTo" or action == "dragTo") and not element_info:
                        self.last_log_message = f"Element with ID {element_id} not found"
                        return False, self.last_log_message, None, None

                    # Get element position
                    if element_info is not None:
                        left, top, right, bottom = element_info['bbox']
                        center_x = (left + right) / 2
                        center_y = (top + bottom) / 2
                else:
                    pattern = re.findall(r'x=(\d+\.?\d*)[,\s]+y=(\d+\.?\d*)', element_id)

                    if pattern:
                        x_str, y_str = pattern[0]
                        x = int(float(x_str))
                        y = int(float(y_str))
                        center_x, center_y = x / self.dpr, y / self.dpr
                        element_id = 0
                        # Insert a "dummy element" at the beginning of the element list
                        for element in self.current_clickable_elements_info:
                            element['id'] += 1
                        self.current_clickable_elements_info.insert(0,
                                                                    {
                                                                        "id": 0,
                                                                        "bbox": [
                                                                            center_x, center_y
                                                                        ],
                                                                        "clickable": True,
                                                                        "active": True,
                                                                        "deprecated": False,
                                                                        "focusable": True
                                                                    }
                                                                    )

            trajectory_data_per_observation = await self._save_info_per_observation_async(element_id)
            trajectory_data_per_observation["step_instruction"] = low_level_instruction_input

            action_details = ""

            # Execute different types of operations
            if "click" in action.lower():
                # Before clicking, check if the element at click coordinates is a select or option
                element_type = await self._get_element_type_at_coords_async(center_x, center_y)

                if element_type == "select":
                    print(f'Clicked on select')
                    action_details = await self._execute_click_action_async(center_x, center_y, action)
                    # Simulate click effect
                    await self.page.evaluate("""
                        ({x, y}) => {
                            const select = document.elementFromPoint(x, y);
                            if (select && select.tagName.toLowerCase() === 'select') {
                                // Save all original states and styles
                                const originalState = {
                                    size: select.size,
                                    style: {
                                        position: select.style.position,
                                        zIndex: select.style.zIndex,
                                        height: select.style.height,
                                        maxHeight: select.style.maxHeight,
                                        overflow: select.style.overflow,
                                        display: select.style.display,
                                        visibility: select.style.visibility,
                                        width: select.style.width,
                                        minWidth: select.style.minWidth,
                                        maxWidth: select.style.maxWidth,
                                        boxSizing: select.style.boxSizing
                                    }
                                };

                                // Save original width for setting expanded width
                                const originalWidth = select.offsetWidth + 'px';

                                // Save options' original styles
                                const optionsOriginalStyle = [];
                                const options = select.querySelectorAll('option');
                                for (let i = 0; i < options.length; i++) {
                                    optionsOriginalStyle.push({
                                        width: options[i].style.width,
                                        boxSizing: options[i].style.boxSizing,
                                        whiteSpace: options[i].style.whiteSpace,
                                        overflow: options[i].style.overflow,
                                        textOverflow: options[i].style.textOverflow
                                    });
                                }

                                // Calculate total number of options
                                let totalOptions = select.options.length;

                                // Set size equal to number of options to make all options visible
                                select.size = Math.min(totalOptions, 30); // Limit max rows to 30

                                // Force display style
                                select.style.position = 'absolute';
                                select.style.zIndex = '99999';
                                select.style.height = 'auto';
                                select.style.maxHeight = '500px';
                                select.style.overflow = 'auto';
                                select.style.display = 'block';
                                select.style.visibility = 'visible';

                                // Ensure width doesn't change
                                select.style.width = originalWidth;
                                select.style.minWidth = originalWidth;
                                select.style.maxWidth = originalWidth;
                                select.style.boxSizing = 'border-box';

                                // Handle option width to prevent them from expanding the dropdown
                                for (let i = 0; i < options.length; i++) {
                                    options[i].style.width = '100%';
                                    options[i].style.boxSizing = 'border-box';
                                    options[i].style.whiteSpace = 'nowrap';
                                    options[i].style.overflow = 'hidden';
                                    options[i].style.textOverflow = 'ellipsis';
                                }

                                // Add event listeners to restore after selection
                                const restoreSelect = () => {
                                    // Restore select element's original state
                                    select.size = originalState.size;

                                    // Restore select element's original style
                                    for (const prop in originalState.style) {
                                        select.style[prop] = originalState.style[prop];
                                    }

                                    // Restore options' original styles
                                    for (let i = 0; i < options.length; i++) {
                                        options[i].style.width = optionsOriginalStyle[i].width;
                                        options[i].style.boxSizing = optionsOriginalStyle[i].boxSizing;
                                        options[i].style.whiteSpace = optionsOriginalStyle[i].whiteSpace;
                                        options[i].style.overflow = optionsOriginalStyle[i].overflow;
                                        options[i].style.textOverflow = optionsOriginalStyle[i].textOverflow;
                                    }

                                    document.removeEventListener('click', closeHandler);
                                    select.removeEventListener('change', changeHandler);
                                };

                                const changeHandler = function() {
                                    restoreSelect();
                                };

                                const closeHandler = function(e) {
                                    if (e.target !== select && !select.contains(e.target)) {
                                        restoreSelect();
                                    }
                                };

                                select.addEventListener('change', changeHandler);

                                // Restore when clicking outside area
                                setTimeout(() => {
                                    document.addEventListener('click', closeHandler);
                                }, 0);
                            }
                        }
                    """, {"x": center_x, "y": center_y})

                elif element_type == "option":
                    print(f'Clicked on option')
                    # Normal click to select option
                    action_details = await self._execute_click_action_async(center_x, center_y, action)
                    # Retract the select's options
                    # await self._reset_parent_select_size_async(center_x, center_y)

                else:
                    action_details = await self._execute_click_action_async(center_x, center_y, action)

            elif action == "write":
                action_details = await self._execute_type_action_async(content)
            elif action == "swipe":
                content = content.split(" ")
                if len(content) == 1:
                    action_details = await self._execute_scroll_action_async(center_x, center_y, direction=content[0])
                elif len(content) == 2:
                    action_details = await self._execute_scroll_action_async(center_x, center_y, direction=content[0],
                                                                             amount=float(content[1]))
            elif action == "open_url":
                action_details = await self._execute_goto_action_async(content)
            elif action == "wait":
                action_details = await self._execute_wait_action_async(content)
            elif action == "dragTo":
                action_details = await self._execute_drag_to_action_async(end_x=center_x, end_y=center_y)
            elif action == "moveTo":
                action_details = await self._execute_move_to_action_async(center_x, center_y)
            elif action == "press":
                action_details = await self._execute_key_press_action_async(content)
            elif action == "hotkey":
                action_details = await self._execute_hot_key_press_action_async(content)
            elif action == "success" or action == "fail":
                action_details = self._execute_terminate_action(action, content)
            elif action == "response":
                action_details = self._execute_response_action(content)

            width, height = trajectory_data_per_observation['width'], trajectory_data_per_observation['height']
            for a in action_details:
                if "x" in a["parameters"] and "y" in a["parameters"]:
                    a["parameters"]["x"] = round(a["parameters"]["x"] / width, 5)
                    a["parameters"]["y"] = round(a["parameters"]["y"] / height, 5)

            trajectory_data_per_observation['action'] = action_details

            self.step_num += 1
            self.trajectory_data_per_trajectory['trajectory'].append(trajectory_data_per_observation)

            if action == "success" or action == "fail":
                await self._end_collect_browser_async()
                return True, f"Operation executed: {action} successful", None, None
            else:
                # Start new round of recording
                await self._do_one_step_in_summary_async()
                # Generate annotated screenshot
                screenshot = await self._get_annotated_screenshot_async()
                self.last_screenshot = screenshot
                self.last_log_message = f"Operation executed: {action} successful"

                return True, f"Operation executed: {action} successful", screenshot, self.page.url
        except Exception as e:
            self.last_log_message = f"Operation execution failed: {str(e)}"
            print(traceback.print_exc())
            return False, self.last_log_message, None, None

    def execute_action(self, action, element_id, content="", low_level_instruction_input=""):
        """Synchronous interface to execute operation"""
        return asyncio.run_coroutine_threadsafe(
            self._execute_action_async(action, element_id, content,
                                       low_level_instruction_input=low_level_instruction_input), self.loop
        ).result()

    async def _execute_click_action_async(self, x, y, click_type):
        """Asynchronously execute click operation"""
        if click_type == "click":
            await self.page.mouse.click(x, y)
            action = [{
                "name": "click",
                "parameters": {
                    "x": x * self.dpr,
                    "y": y * self.dpr
                }
            }]
        elif click_type == "doubleClick":
            await self.page.mouse.dblclick(x, y)
            action = [{
                "name": "doubleClick",
                "parameters": {
                    "x": x * self.dpr,
                    "y": y * self.dpr
                }
            }]
        elif click_type == "rightClick":
            await self.page.mouse.click(x, y, button="right")
            action = [{
                "name": "rightClick",
                "parameters": {
                    "x": x * self.dpr,
                    "y": y * self.dpr
                }
            }]

        for _ in range(6):  # 6 x 500ms = 3000ms
            print(f'First 500ms started')
            await self.page.wait_for_timeout(500)

        return action

    async def _execute_type_action_async(self, content):
        """Asynchronously execute input operation"""
        await self.page.keyboard.type(content)
        await self.page.wait_for_timeout(500)
        return [{
            "name": "write",
            "parameters": {
                "message": content
            }
        }]

    async def _execute_scroll_action_async(self, x=None, y=None, direction="up", amount=0.7):
        """Asynchronously execute scroll operation"""
        # Validate scroll direction
        if direction not in ["up", "down", "left", "right"]:
            direction = "up"

        action = []
        # delta_x > 0, scroll right = left; delta_x < 0, scroll left = right; delta_y > 0, scroll down = up; delta_y < 0, scroll up = down
        if direction in ["up", "down"]:
            distance = - self.css_height * amount if direction == "down" else self.css_height * amount
            delta_x, delta_y = 0, distance
        else:  # direction in ["left", "right"]
            distance = - self.css_width * amount if direction == "right" else self.css_width * amount
            delta_x, delta_y = distance, 0

        # Scroll logic
        if x is not None and y is not None:
            # If x and y are provided, scroll at specified position
            await self.page.mouse.move(x, y)
            await self.page.mouse.wheel(delta_x, delta_y)
            action.append({
                "name": "moveTo",
                "parameters": {
                    "x": x * self.dpr,
                    "y": y * self.dpr
                }
            })
        else:
            # If x and y are not provided, directly scroll main page
            await self.page.evaluate(
                f"window.scrollBy({delta_x}, {delta_y});"
            )

        # Wait for a while to simulate scroll completion
        for _ in range(6):  # 6 x 500ms = 3000ms
            await self.page.wait_for_timeout(50)

        # Return scroll operation description
        action.append({
            "name": "swipe",
            "parameters": {
                "direction": direction,
                "amount": amount
            }
        })
        return action

    def _execute_response_action(self, content):
        return [{
            "name": "response",
            "parameters": {
                "answer": content
            }
        }]

    async def _execute_goto_action_async(self, url):
        """Asynchronously navigate to specified URL"""
        await self.page.goto(url, wait_until="networkidle")
        await self.page.wait_for_timeout(500)
        return [{
            "name": "open_url",
            "parameters": {
                "url": url
            }
        }]

    async def _execute_wait_action_async(self, wait_time):
        """Asynchronously wait operation"""
        wait_time = int(wait_time) if wait_time.isdigit() else 3
        await asyncio.sleep(wait_time)
        return [{
            "name": "wait",
            "parameters": {
                "seconds": wait_time
            }
        }]

    async def _execute_drag_to_action_async(self, end_x, end_y):
        """Asynchronously drag operation"""
        await self.page.mouse.down(button='left')
        await self.page.mouse.move(end_x, end_y)
        await self.page.mouse.up(button='left')
        for _ in range(6):  # 6 x 500ms = 3000ms
            await self.page.wait_for_timeout(500)
        return [{
            "name": "dragTo",
            "parameters": {
                "x": end_x * self.dpr,
                "y": end_y * self.dpr
            }
        }]

    async def _execute_move_to_action_async(self, x, y):
        """Asynchronously mouse move operation"""
        await self.page.mouse.move(x, y)
        for _ in range(6):  # 6 x 500ms = 3000ms
            await self.page.wait_for_timeout(200)
        return [{
            "name": "moveTo",
            "parameters": {
                "x": x * self.dpr,
                "y": y * self.dpr
            }
        }]

    async def _execute_key_press_action_async(self, key):
        """Asynchronously key press operation"""
        playwright_key = PLAYWRIGHT_KEY_MAPPING.get(key.lower(), key)
        await self.page.keyboard.press(playwright_key)
        for _ in range(6):  # 6 x 500ms = 3000ms
            await self.page.wait_for_timeout(500)
        return [{
            "name": "press",
            "parameters": {
                "keys": key
            }
        }]

    async def _execute_hot_key_press_action_async(self, key_list: str):
        """Asynchronously combination key operation"""
        keys = key_list.strip().split(" ")
        playwright_keys = [PLAYWRIGHT_KEY_MAPPING.get(key.lower(), key) for key in keys]

        for i, playwright_key in enumerate(playwright_keys):
            await self.page.keyboard.down(playwright_key)

        for playwright_key in reversed(playwright_keys[:-1]):
            await self.page.keyboard.up(playwright_key)

        for _ in range(6):  # 6 x 500ms = 3000ms
            await self.page.wait_for_timeout(200)
        return [{
            "name": "hotkey",
            "parameters": {
                "args": keys,
            }
        }]

    def _execute_terminate_action(self, status, info):
        """Termination operation"""
        return [{
            "name": "terminate",
            "parameters": {
                "status": status,
                "info": info
            }
        }]

    async def _save_info_per_observation_async(self, element_id: int):
        """Asynchronously save observation data"""
        trajectory_data_per_observation = copy.deepcopy(WEB_TRAJECTORY_TEMPLATE)
        img_path = os.path.join(self.img_dir, f"{self.step_num}.png")
        objects_path = os.path.join(self.object_dir, f"{self.step_num}.json")

        trajectory_data_per_observation['observation'] = os.path.relpath(img_path, self.trajectory_dir)
        trajectory_data_per_observation['objects'] = os.path.relpath(objects_path, self.trajectory_dir)
        trajectory_data_per_observation['reference_idx'] = int(element_id) if isinstance(element_id, int) else None

        # Save image and element information
        await self.page.screenshot(path=img_path)

        scaled_clickable_elements_info = [
            {**elem, 'bbox': [coord * self.dpr for coord in elem['bbox']]}
            for elem in self.current_clickable_elements_info
        ]

        with open(objects_path, 'w', encoding='utf-8') as f:
            json.dump(scaled_clickable_elements_info, f, ensure_ascii=False, indent=4)

        with Image.open(img_path) as img:
            trajectory_data_per_observation['width'], trajectory_data_per_observation['height'] = img.size
        return trajectory_data_per_observation

    def save_info_per_observation(self, element_id: int):
        """Synchronous interface to save observation data"""
        return asyncio.run_coroutine_threadsafe(
            self._save_info_per_observation_async(element_id), self.loop
        ).result()

    def get_history_info(self):
        """Return historical screenshot information and operation information"""
        if self.trajectory_data_per_trajectory:
            traj_info = self.trajectory_data_per_trajectory["trajectory"][1:]  # Ignore the first one
            return [Image.open(os.path.join(self.trajectory_dir, info["observation"])) for info in traj_info], [
                info["action"][0] for info in traj_info]
        else:
            return [], []

    async def _get_annotated_screenshot_async(self):
        """
        Asynchronously get annotated screenshot, ensuring numeric annotations don't exceed screen boundaries.
        """
        print(f'Getting annotated screenshot')
        if not self.page:
            return None

        # Get screenshot
        screenshot_bytes = await self.page.screenshot()
        screenshot = Image.open(io.BytesIO(screenshot_bytes))

        # Get screenshot width and height
        img_width, img_height = screenshot.size

        # Create drawing object
        draw = ImageDraw.Draw(screenshot)

        # Try to load font
        try:
            font = ImageFont.truetype("arial.ttf", 16)
        except:
            font = ImageFont.load_default()

        # Draw element borders and IDs
        if self.current_clickable_elements_info:
            for elem in self.current_clickable_elements_info:
                left, top, right, bottom = [coord * self.dpr for coord in elem['bbox']]
                draw.rectangle([(left, top), (right, bottom)], outline="red", width=2)

                # Determine initial position of annotation box (default at element top)
                label_x = left
                label_y = top - 20  # Default above element

                # Check if exceeds top of screen
                if label_y < 0:
                    label_y = bottom + 5  # If exceeds top, move to below element

                # Check if exceeds right of screen
                if label_x + 30 > img_width:
                    label_x = img_width - 35  # Ensure annotation box doesn't exceed right boundary

                # Check if exceeds left of screen
                if label_x < 0:
                    label_x = 5  # Ensure annotation box doesn't exceed left boundary

                # Check if exceeds bottom of screen (prevent annotation box from exceeding below)
                if label_y + 20 > img_height:
                    label_y = top - 25  # If exceeds bottom, move to above element

                # Draw annotation box
                # draw.rectangle([(label_x, label_y), (label_x + 30, label_y + 20)], fill="white", outline="black", width=1)
                # draw.text((label_x + 5, label_y + 2), f"{elem['id']}", fill="black", font=font)

        return screenshot

    def get_annotated_screenshot(self):
        """Synchronous interface to get annotated screenshot"""
        return asyncio.run_coroutine_threadsafe(
            self._get_annotated_screenshot_async(), self.loop
        ).result()

    async def _cleanup_async(self):
        """Asynchronously clean up resources"""
        print(f'Playwright worker clean up!')
        try:
            if self.browser:
                await self.browser.close()
            if self.playwright:
                await self.playwright.stop()
        except Exception as e:
            print(f"Failed to clean up resources: {e}")

    def cleanup(self):
        """Synchronous interface to clean up resources"""
        try:
            if self.loop.is_running():
                asyncio.run_coroutine_threadsafe(self._cleanup_async(), self.loop).result()
            else:
                asyncio.run(self._cleanup_async())
        except Exception as e:
            print(f"Failed to clean up resources: {e}")

    def start_background_loop(self):
        """Start background event loop"""
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def initialize(self):
        """Initialize background event loop thread"""
        self.browser_thread = Thread(target=self.start_background_loop, daemon=True)
        self.browser_thread.start()


# Get or create session-associated PlaywrightWorker
def get_worker(session_id, root_dir):
    """Get or create PlaywrightWorker instance for session"""
    print(f'User with {session_id} come')
    if session_id not in session_workers:
        # Create new AsyncPlaywrightWorker and store in dictionary
        worker = AsyncPlaywrightWorker(root_dir, session_id)
        worker.initialize()  # Start background event loop
        session_workers[session_id] = worker
        print(f'Create a new playwright worker!')
    return session_workers[session_id]


# Gradio interface
def create_gradio_interface(root_dir):
    # Initialize global variables
    os.makedirs(root_dir, exist_ok=True)

    def reset_browser(session_id):
        """Launch browser"""
        pw_worker = get_worker(session_id, root_dir)
        print(f'pw worker: {pw_worker}')
        success, message = pw_worker.reset_browser()
        gr.Info('Browser restart successful, current collection trajectory cleared')
        return message, None

    def start_collect(url, query, session_id):
        """Start collection"""
        if not url or not query:
            return "URL and query instruction cannot be empty", None
        pw_worker = get_worker(session_id, root_dir)
        success, message, screenshot = pw_worker.start_collect_browser(url, query)
        key = url + ';' + query
        print(eval_dict[key] if key in eval_dict else {})
        return message, screenshot, screenshot.copy(), eval_dict[key] if key in eval_dict else {}, url

    def execute_action(action, screenshot, element_id: str, content, low_level_instruction_input, session_id, url):
        """Execute operation"""
        pw_worker = get_worker(session_id, root_dir)
        success, message, screenshot_next, cur_url = pw_worker.execute_action(action, element_id, content,
                                                                              low_level_instruction_input)
        if success:
            return message, screenshot_next, "", "", "", screenshot_next.copy(), cur_url
        else:
            return message, screenshot, "", "", "", screenshot.copy(), url

    def terminate_execute_action(action, element_id: str, content, session_id):
        pw_worker = get_worker(session_id, root_dir)
        success, message, screenshot, cur_url = pw_worker.execute_action(action, element_id, content)
        gr.Info(f'Collection ended, browser automatically reset, please continue collecting next trajectory')
        return message, screenshot, "", "", "", cur_url

    def login_user(username):
        """User login function"""
        if not username.strip():
            return gr.update(visible=True), gr.update(visible=False), "", "Please enter a valid username"
        else:
            return gr.update(visible=False), gr.update(visible=True), username + "_" + datetime.now().strftime(
                '%m%d%H%M%S'), f"Welcome {username}! You can start collecting trajectories."

    # Cleanup function on program termination
    def cleanup_all_workers():
        print("Cleaning up all session resources...")
        for worker_id, worker in list(session_workers.items()):
            try:
                worker.cleanup()
                print(f"Cleaned up resources for session {worker_id}")
            except Exception as e:
                print(f"Error cleaning up resources for session {worker_id}: {e}")
            # Delete from dictionary
            del session_workers[worker_id]

    def on_screenshot_click(image, evt: gr.SelectData):
        # Get click coordinates
        x, y = evt.index

        # Copy image to avoid modifying original image
        if isinstance(image, np.ndarray):
            img = Image.fromarray(image)
        else:
            # If PIL image, copy it
            img = image.copy() if image else Image.new('RGB', (500, 500), color='white')

        # Create drawing object
        draw = ImageDraw.Draw(img)
        draw.ellipse((x - 5, y - 5, x + 5, y + 5), fill='red', outline='black')

        # Return marked image and click coordinates
        return img, f"x={x}, y={y}"

    atexit.register(cleanup_all_workers)

    with gr.Blocks(title="Web Trajectory Collection System") as demo:
        with open('util/webarena_task_template/task_info/eval.json', 'r', encoding='utf-8') as f:
            eval_dict = json.load(f)

        # User session and login status
        session_id = gr.State("")

        # State variable for original image
        screenshot_origin = gr.State(None)

        # Main interface
        with gr.Row():
            gr.Markdown("# Web Trajectory Collection System", elem_classes="title")
            with gr.Accordion("User Guide", open=False) as help_accordion:
                gr.Markdown(helper_content)

        # with gr.Accordion("Shopping Website Reference Tasks", open=False):
        #     with open('util/webarena_task_template/task_info/shopping_tasks.json', 'r', encoding='utf-8') as f:
        #         task_info = json.load(f)
        #     gr.JSON(task_info)
        # with gr.Accordion("ShoppingAdmin Website Reference Tasks", open=False):
        #     with open('util/webarena_task_template/task_info/shopping_admin_tasks.json', 'r', encoding='utf-8') as f:
        #         task_info = json.load(f)
        #     gr.JSON(task_info)
        # with gr.Accordion("Reddit Website Reference Tasks", open=False):
        #     with open('util/webarena_task_template/task_info/reddit_tasks.json', 'r', encoding='utf-8') as f:
        #         task_info = json.load(f)
        #     gr.JSON(task_info)
        # with gr.Accordion("Gitlab Website Reference Tasks", open=False):
        #     with open('util/webarena_task_template/task_info/gitlab_tasks.json', 'r', encoding='utf-8') as f:
        #         task_info = json.load(f)
        #     gr.JSON(task_info)
        # with gr.Accordion("Map Website Reference Tasks", open=False):
        #     with open('util/webarena_task_template/task_info/map_tasks.json', 'r', encoding='utf-8') as f:
        #         task_info = json.load(f)
        #     gr.JSON(task_info)

        # Login interface
        with gr.Column(visible=True) as login_group:
            username_input = gr.Textbox(label="Please enter your username (full name spelling)",
                                        placeholder="eg. yangbowen")
            login_btn = gr.Button("Confirm", variant="primary", scale=1, size="lg")

        # Annotation interface - initially hidden
        with gr.Column(visible=False) as main_group:
            # Display current user at top
            current_user = gr.Textbox(label="Current User", interactive=False)

            with gr.Row():
                with gr.Column(scale=0.5):
                    # Browser settings
                    with gr.Column():
                        gr.Markdown("### Browser Settings")
                        start_browser_btn = gr.Button("Launch Browser/Reset Browser", variant="primary")

                    # Collection controls
                    with gr.Column():
                        gr.Markdown("### Collection Controls")
                        url_input = gr.Textbox(label="URL", value="https://bilibili.com")
                        high_level_query_input = gr.Textbox(label="Task Instruction",
                                                            value="Watch League of Legends livestream", lines=1)
                        low_level_instruction_input = gr.Textbox(label="Current Step Instruction", value="",
                                                                 placeholder="Click the input box at the top of the page (can be empty)",
                                                                 lines=1)
                        with gr.Accordion("Reference Answers", open=True):
                            eval_info = gr.JSON(label="Reference Answers")

                        start_collect_btn = gr.Button("Start Collection", variant="primary")

                    # Operation execution
                    with gr.Column():
                        gr.Markdown("### Operation Execution")

                        with gr.Row():
                            action_dropdown = gr.Dropdown(
                                choices=["click", "write", "swipe", "doubleClick", "rightClick", "open_url",
                                         "wait", "press", "hotkey", "moveTo", "dragTo", "response"],
                                label="Normal Operations",
                                value="click"
                            )
                            terminate_dropdown = gr.Dropdown(
                                choices=["success", "fail"],
                                label="Termination Operations",
                                value="success"
                            )

                        element_id_input = gr.Textbox(label="Element ID",
                                                      info="Click on the screenshot to select element to operate/Enter ID of element to operate")
                        content_input = gr.Textbox(label="Operation Content",
                                                   info="Such as input text, wait time, key press, etc.")
                        with gr.Accordion("Common Operation Contents", open=False):
                            gr.Examples(
                                examples=[
                                    "enter", "alt a delete", "pagedown", "pageup", "ctrl c", "ctrl v", "down", "up"
                                ],
                                inputs=content_input,
                                label=""
                            )

                        with gr.Row():
                            execute_btn = gr.Button("Execute Normal Operation", variant="primary")
                            terminate_btn = gr.Button("Execute Termination Operation", variant="stop")

                with gr.Column(scale=2):
                    # Screenshot display
                    screenshot_output = gr.Image(label="Current Browser Screenshot", type="pil", interactive=True)
                    current_url = gr.Textbox(label="Current Page URL", interactive=False)
                    log_output = gr.Textbox(label="Operation Log", lines=5, interactive=False)

        # Click image to select position
        screenshot_output.select(
            on_screenshot_click,
            inputs=[screenshot_origin],
            outputs=[screenshot_output, element_id_input]
        )

        # Login event handling
        login_btn.click(
            login_user,
            inputs=[username_input],
            outputs=[login_group, main_group, session_id, current_user]
        )

        # Annotation feature event handling (only usable after login)
        start_browser_btn.click(
            reset_browser,
            inputs=[session_id],
            outputs=[log_output, screenshot_output]
        )

        start_collect_btn.click(
            start_collect,
            inputs=[url_input, high_level_query_input, session_id],
            outputs=[log_output, screenshot_output, screenshot_origin, eval_info, current_url]
        )

        execute_btn.click(
            execute_action,
            inputs=[action_dropdown, screenshot_output, element_id_input, content_input, low_level_instruction_input,
                    session_id, current_url],
            outputs=[log_output, screenshot_output, element_id_input, content_input, low_level_instruction_input,
                     screenshot_origin, current_url]
        )

        terminate_btn.click(
            terminate_execute_action,
            inputs=[terminate_dropdown, element_id_input, content_input, session_id],
            outputs=[log_output, screenshot_output, content_input, element_id_input, low_level_instruction_input,
                     current_url]
        )

        # Removed load logic TODO: Is it still needed?
    return demo


def clear_root_dir(root_dir):
    """
    Clean up folder structure in root directory:
    1. Check second-level folders, if no trajectory.json file, delete the folder
    2. If first-level folder becomes empty (no files or subdirectories), also delete it

    Args:
        root_dir: Root directory path
    """
    if not os.path.exists(root_dir) or not os.path.isdir(root_dir):
        print(f"Directory does not exist or is not a valid directory: {root_dir}")
        return

    print(f"Starting to clean directory: {root_dir}")
    deleted_count = 0

    # Traverse first-level folders
    first_level_dirs = [d for d in os.listdir(root_dir) if os.path.isdir(os.path.join(root_dir, d))]

    valid_cnt = 0
    for first_dir in tqdm(first_level_dirs):
        first_dir_path = os.path.join(root_dir, first_dir)

        # Traverse second-level folders
        second_level_dirs = [d for d in os.listdir(first_dir_path) if os.path.isdir(os.path.join(first_dir_path, d))]

        for second_dir in second_level_dirs:
            second_dir_path = os.path.join(first_dir_path, second_dir)
            trajectory_file = os.path.join(second_dir_path, "trajectory.json")

            # Check if trajectory.json exists
            if not os.path.exists(trajectory_file):
                print(f"Deleting folder without trajectory.json: {second_dir_path}")
                shutil.rmtree(second_dir_path)
                deleted_count += 1

        # After deleting second-level folders, check if first-level folder became empty
        remaining_items = os.listdir(first_dir_path)

        if len(remaining_items) == 0:
            print(f"Deleting empty first-level folder: {first_dir_path}")
            shutil.rmtree(first_dir_path)
            deleted_count += 1
        else:
            print(f"First-level folder {first_dir} retained, contains {len(remaining_items)} items")
            valid_cnt += len(remaining_items)
            if len(remaining_items) < 10:  # Limit output count to avoid lengthy logs
                print(f"Retained items: {remaining_items}")

    print(f"Cleanup complete. {deleted_count} folders deleted, {valid_cnt} valid trajectories")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Web Trajectory Collection System")
    parser.add_argument('--port', type=int, default=10000, help="Gradio service port")
    parser.add_argument('--root_dir', type=str, default='./web_semi_data_v3', help="Data storage root directory")
    args = parser.parse_args()

    os.makedirs(args.root_dir, exist_ok=True)

    # Clean up empty folders
    clear_root_dir(args.root_dir)

    # Launch Gradio interface
    demo = create_gradio_interface(args.root_dir)
    demo.launch(server_port=args.port, server_name='0.0.0.0', share=True)