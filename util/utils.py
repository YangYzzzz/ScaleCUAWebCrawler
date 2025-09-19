import os
import random
import re
import string
import time
import urllib
from datetime import datetime

from PIL import Image
from filelock import FileLock
from tqdm import tqdm
import hashlib
import json
import cv2
import numpy as np


def extract_urls_from_cdx(cdx_file_path):
    """
    Extract URLs from a CDX file.

    Args:
        cdx_file_path: Path to the CDX file

    Returns:
        List of non-empty URLs
    """
    urls = []
    with open(cdx_file_path, 'r', encoding='utf-8') as file:
        for line in tqdm(file):
            line = line.strip().rstrip(',').strip()
            if line:
                try:
                    # Parse line as a JSON list
                    url_list = json.loads(line)
                    if isinstance(url_list, list):
                        urls.extend(url_list)  # Append each URL in the list to the main URLs list
                    else:
                        print(f"Skipping non-list entry: {line}")
                except json.JSONDecodeError:
                    print(f"Skipping malformed JSON line: {line}")
    return [url for url in urls if url.strip()]  # Filter out empty URLs


def generate_unique_filename(it, depth, prefix='', ext="png"):
    """
    Generate a unique filename: URL prefix + timestamp + iteration number + depth

    Args:
        it: Iteration number
        depth: Step depth
        prefix: Optional prefix string
        ext: File extension (default: png)

    Returns:
        Unique filename string
    """
    timestamp = int(time.time() * 1000)  # Millisecond timestamp
    # rand_str = ''.join(random.choices(string.ascii_letters + string.digits, k=8))  # 8-character random string
    return f"{prefix}_{timestamp}_iter_{it}_step_{depth}.{ext}"


def generate_unique_folder(prefix=''):
    """
    Generate a unique folder name containing date and time.

    Args:
        prefix (str): Optional prefix string.

    Returns:
        str: Generated unique folder name.
    """
    # Get formatted current time string
    timestamp = datetime.now().strftime('%m%d%H%M%S')  # Format: MMDDHHMISS
    return f"{prefix}_{timestamp}" if prefix else timestamp


def generate_url_hash(url):
    """
    Generate a hash code for a URL.

    Args:
        url: URL string

    Returns:
        First 10 characters of the MD5 hash
    """
    md5 = hashlib.md5()
    md5.update(url.encode('utf-8'))
    return md5.hexdigest()[:10]


def can_be_filtered(before_img_path, after_img_path):
    """
    Check if screenshots should be filtered based on whiteness.

    Args:
        before_img_path: Path to the before screenshot
        after_img_path: Path to the after screenshot

    Returns:
        True if either screenshot is mostly white
    """
    return is_white_screenshot(after_img_path) or is_white_screenshot(before_img_path)
    # return False


def is_white_screenshot(img_path, white_threshold=0.99):
    """
    Check if a screenshot is predominantly white.

    Args:
        img_path: Path to the image
        white_threshold: Threshold ratio for white pixels (default: 0.99)

    Returns:
        True if the white pixel ratio exceeds the threshold
    """
    image = Image.open(img_path).convert("RGB")  # Convert to RGB mode
    img_array = np.array(image)  # Convert to NumPy array

    # Calculate the number of white pixels (close to 255,255,255)
    white_pixels = np.all(img_array >= [254, 254, 254], axis=-1)  # Allow slight deviation
    white_ratio = np.sum(white_pixels) / white_pixels.size  # Proportion of white pixels
    # print(f'White ratio: {white_ratio}')
    return white_ratio > white_threshold  # Whether it exceeds 99%


def screenshot_no_change(before_img_path, after_img_path, diff_threshold=0.001):
    """
    Calculate pixel differences between two screenshots using a threshold.
    Alternative methods could include MSE, etc.

    Args:
        before_img_path: Path to the before screenshot
        after_img_path: Path to the after screenshot
        diff_threshold: Threshold for pixel difference ratio (default: 0.001)

    Returns:
        True if the difference ratio is below the threshold
    """
    img1 = cv2.imread(before_img_path)
    img2 = cv2.imread(after_img_path)

    if img1.shape != img2.shape:
        return False

    diff = cv2.absdiff(img1, img2)  # Calculate pixel differences
    diff_gray = cv2.cvtColor(diff, cv2.COLOR_BGR2GRAY)  # Convert to grayscale
    non_zero_count = np.count_nonzero(diff_gray)  # Count changed pixels
    total_pixels = diff_gray.size
    diff_ratio = non_zero_count / total_pixels

    # print(f"Pixel change ratio: {diff_ratio:.4f}")
    return diff_ratio < diff_threshold


harmful_url_suffix = ['robots.txt', 'sex', 'adult', 'xxx', 'porn']


def is_filtered_url(url_dict):
    """
    Check if a URL should be filtered based on a predefined list.

    Args:
        url_dict: Dictionary containing URL information

    Returns:
        True if the URL should be filtered
    """
    return False
    filter_url_list = load_filtered_urls()
    if url_dict.get("url") in filter_url_list:
        return True
    return False


# Global variables for multi-process handling of filtered URLs
LOCK_FILE = "url_folder/filter_url.lock"
FILTER_FILE = "url_folder/filter_url.json"


def init_filter_tool(url_filter_list_path):
    """
    Initialize the URL filtering tool.

    Args:
        url_filter_list_path: Path to the filter list file
    """
    global LOCK_FILE, FILTER_FILE
    FILTER_FILE = url_filter_list_path
    LOCK_FILE = url_filter_list_path[:-5] + ".lock"
    if not os.path.exists(FILTER_FILE):
        with open(FILTER_FILE, "w") as f:
            json.dump([], f)


def load_filtered_urls():
    """
    Load the list of filtered URLs.

    Returns:
        List of filtered URLs
    """
    try:
        with open(FILTER_FILE, "r") as f:
            return json.load(f)
    except Exception:
        return []


def save_filtered_url_with_lock(url):
    """
    Save an inaccessible URL using file lock for thread safety.

    Args:
        url: URL to be added to the filter list
    """
    lock = FileLock(LOCK_FILE)  # Create file lock
    with lock:  # Acquire lock
        filtered_urls = load_filtered_urls()
        if url not in filtered_urls:
            filtered_urls.append(url)
            with open(FILTER_FILE, "w") as f:
                json.dump(filtered_urls, f)


def calculate_iou(bbox1, bbox2):
    """
    Calculate Intersection over Union (IoU) between two bounding boxes.

    Args:
        bbox1: First bounding box [x1, y1, x2, y2]
        bbox2: Second bounding box [x1, y1, x2, y2]

    Returns:
        IoU ratio between 0 and 1
    """
    x_left = max(bbox1[0], bbox2[0])
    y_top = max(bbox1[1], bbox2[1])
    x_right = min(bbox1[2], bbox2[2])
    y_bottom = min(bbox1[3], bbox2[3])

    if x_right < x_left or y_bottom < y_top:
        return 0.0

    intersection_area = (x_right - x_left) * (y_bottom - y_top)

    bbox1_area = (bbox1[2] - bbox1[0]) * (bbox1[3] - bbox1[1])
    bbox2_area = (bbox2[2] - bbox2[0]) * (bbox2[3] - bbox2[1])

    union_area = bbox1_area + bbox2_area - intersection_area
    if union_area > 0:
        return intersection_area / union_area
    else:
        return 0


def is_uniform_color(img, left, top, right, bottom):
    """
    Determine if pixels in a given rectangular area are of uniform color.

    Args:
        img: Image array
        left, top, right, bottom: Coordinates of the rectangle

    Returns:
        True if the area is of uniform color, False otherwise
    """
    left, top, right, bottom = int(left), int(top), int(right), int(bottom)
    roi = img[top:bottom, left:right]
    unique_colors = np.unique(roi.reshape(-1, roi.shape[2]), axis=0)
    if len(unique_colors) == 1:
        return True
    else:
        return False


def extract_domain_name(url):
    """
    Extract domain name from URL and replace dots with underscores.
    Supports regular domains and IP:port formats.

    Args:
        url: Original URL string, e.g., "https://youtube.com", "https://www.youtube.com/watch?v=12345",
             or "http://192.168.1.1:8080"

    Returns:
        str: Formatted domain name, e.g., "youtube_com" or "192_168_1_1"
    """
    # Ensure URL has protocol prefix
    if not url.startswith(('http://', 'https://')):
        url = 'https://' + url

    # Parse URL using urllib
    parsed_url = urllib.parse.urlparse(url)

    # Extract domain (netloc)
    domain = parsed_url.netloc

    # Handle possible port number
    if ':' in domain:
        domain_part = domain.split(':')[0]  # Get part before colon (IP or domain)
    else:
        domain_part = domain

    # Check if it's an IP address format
    ip_pattern = r'^(\d{1,3}\.){3}\d{1,3}$'
    if re.match(ip_pattern, domain_part):
        # It's an IP address, directly replace dots with underscores
        return domain_part.replace('.', '_')
    else:
        # It's a domain, remove www prefix and replace dots with underscores
        domain_part = re.sub(r'^www\.', '', domain_part)
        return domain_part.replace('.', '_')


# List of text that shouldn't be clicked
NO_CLICKABLE_TEXT = ["中文", "English", "退出", "reject all", "deactivate account", "sign out", "log out", "logout",
                     "signout", "change language", "switch language", "登出", "注销", "语言", "取消登录"]

# None means we don't need to fill it
WEB_GROUNDING_DATA_TEMPLATE = {
    "query": None,
    "application": "chrome",
    "platform_type": "web",
    "url": None,
    "trajectory": []
}

WEB_TRAJECTORY_TEMPLATE = {
    "observation": None,
    "screenshot_caption": None,
    "rationale": None,
    "step_instruction": None,
    "action": [],  # Currently list element length is 1, one click is enough, click coordinates are absolute
    "width": None,
    "height": None,
    "objects": None,
    "reference_idx": -1
}

WEB_OBJECT_TEMPLATE = {
    "id": 1,
    "type": "label",
    "name": "text",
    "bbox": [1, 2, 3, 4]  # Top-left, bottom-right
}

interactive_roles = [
    "button",  # Button, needs to be clicked
    "link",  # Link, usually opens a new page
    "checkbox",  # Checkbox (can be selected/deselected)
    "radio",  # Radio button
    "switch",  # Switch (similar to checkbox)
    "combobox",  # Expandable dropdown selection box
    "listbox",  # List selection box
    "menuitem",  # Menu item
    "tab",  # Tab (usually in tabpanel)
    "treeitem",  # Clickable item in a tree structure
    "slider",  # Slider control
    "spinbutton",  # Numeric input box
    "textbox",  # Text input box (like <input type="text">)
    "searchbox",  # Search box
    "gridcell"  # Interactive table cell (usually with grid)
]

structural_roles = [
    "group",  # Logical grouping (like fieldset)
    "heading",  # Heading (like h1-h6)
    "region",  # Logical region (like main, section)
    "form",  # Form
    "list",  # Unordered/ordered list
    "listitem",  # List item (like <li>)
    "table",  # Table
    "row",  # Table row
    "cell",  # Table cell (non-interactive)
    "article",  # Article content
    "banner",  # Page banner (like header)
    "navigation",  # Navigation bar
    "contentinfo",  # Footer
    "main",  # Main content area
    "tabpanel",  # Tab panel (for tab)
    "application",  # Web application area
    "alert",  # Alert message
    "dialog",  # Dialog box (like modal)
    "tooltip",  # Tooltip (shown when mouse hovers)
    "RootWebArea",
    "generic"
]

PLAYWRIGHT_KEY_MAPPING = {
    "accept": "Accept",
    "add": "Add",
    "alt": "Alt",
    "altleft": "AltLeft",
    "altright": "AltRight",
    "apps": "Apps",
    "backspace": "Backspace",
    "browserback": "BrowserBack",
    "browserfavorites": "BrowserFavorites",
    "browserforward": "BrowserForward",
    "browserhome": "BrowserHome",
    "browserrefresh": "BrowserRefresh",
    "browsersearch": "BrowserSearch",
    "browserstop": "BrowserStop",
    "capslock": "CapsLock",
    "clear": "Clear",
    "convert": "Convert",
    "ctrl": "Control",
    "ctrlleft": "ControlLeft",
    "ctrlright": "ControlRight",
    "decimal": "Decimal",
    "del": "Delete",
    "delete": "Delete",
    "divide": "Divide",
    "down": "ArrowDown",
    "end": "End",
    "enter": "Enter",
    "esc": "Escape",
    "escape": "Escape",
    "execute": "Execute",
    "f1": "F1",
    "f10": "F10",
    "f11": "F11",
    "f12": "F12",
    "f13": "F13",
    "f14": "F14",
    "f15": "F15",
    "f16": "F16",
    "f17": "F17",
    "f18": "F18",
    "f19": "F19",
    "f2": "F2",
    "f20": "F20",
    "f21": "F21",
    "f22": "F22",
    "f23": "F23",
    "f24": "F24",
    "f3": "F3",
    "f4": "F4",
    "f5": "F5",
    "f6": "F6",
    "f7": "F7",
    "f8": "F8",
    "f9": "F9",
    "final": "Final",
    "fn": "Fn",
    "hanguel": "Hanguel",
    "hangul": "Hangul",
    "hanja": "Hanja",
    "help": "Help",
    "home": "Home",
    "insert": "Insert",
    "junja": "Junja",
    "kana": "Kana",
    "kanji": "Kanji",
    "launchapp1": "LaunchApp1",
    "launchapp2": "LaunchApp2",
    "launchmail": "LaunchMail",
    "launchmediaselect": "LaunchMediaSelect",
    "left": "ArrowLeft",
    "modechange": "ModeChange",
    "multiply": "Multiply",
    "nexttrack": "MediaTrackNext",
    "nonconvert": "NonConvert",
    "num0": "Numpad0",
    "num1": "Numpad1",
    "num2": "Numpad2",
    "num3": "Numpad3",
    "num4": "Numpad4",
    "num5": "Numpad5",
    "num6": "Numpad6",
    "num7": "Numpad7",
    "num8": "Numpad8",
    "num9": "Numpad9",
    "numlock": "NumLock",
    "pagedown": "PageDown",
    "pageup": "PageUp",
    "pause": "Pause",
    "pgdn": "PageDown",
    "pgup": "PageUp",
    "playpause": "MediaPlayPause",
    "prevtrack": "MediaTrackPrevious",
    "print": "Print",
    "printscreen": "PrintScreen",
    "prntscrn": "PrintScreen",
    "prtsc": "PrintScreen",
    "prtscr": "PrintScreen",
    "return": "Enter",
    "right": "ArrowRight",
    "scrolllock": "ScrollLock",
    "select": "Select",
    "separator": "Separator",
    "shift": "Shift",
    "shiftleft": "ShiftLeft",
    "shiftright": "ShiftRight",
    "sleep": "Sleep",
    "space": "Space",
    "stop": "MediaStop",
    "subtract": "Subtract",
    "tab": "Tab",
    "up": "ArrowUp",
    "volumedown": "VolumeDown",
    "volumemute": "VolumeMute",
    "volumeup": "VolumeUp",
    "win": "Meta",
    "winleft": "MetaLeft",
    "winright": "MetaRight",
    "yen": "Yen",
    "command": "Meta",
    "option": "Alt",
    "optionleft": "AltLeft",
    "optionright": "AltRight",
}

KEYBOARD_KEYS = [
    "\t",
    "\n",
    "\r",
    " ",
    "!",
    '"',
    "#",
    "$",
    "%",
    "&",
    "'",
    "(",
    ")",
    "*",
    "+",
    ",",
    "-",
    ".",
    "/",
    "0",
    "1",
    "2",
    "3",
    "4",
    "5",
    "6",
    "7",
    "8",
    "9",
    ":",
    ";",
    "<",
    "=",
    ">",
    "?",
    "@",
    "[",
    "\\",
    "]",
    "^",
    "_",
    "`",
    "a",
    "b",
    "c",
    "d",
    "e",
    "f",
    "g",
    "h",
    "i",
    "j",
    "k",
    "l",
    "m",
    "n",
    "o",
    "p",
    "q",
    "r",
    "s",
    "t",
    "u",
    "v",
    "w",
    "x",
    "y",
    "z",
    "{",
    "|",
    "}",
    "~",
    "accept",
    "add",
    "alt",
    "altleft",
    "altright",
    "apps",
    "backspace",
    "browserback",
    "browserfavorites",
    "browserforward",
    "browserhome",
    "browserrefresh",
    "browsersearch",
    "browserstop",
    "capslock",
    "clear",
    "convert",
    "ctrl",
    "ctrlleft",
    "ctrlright",
    "decimal",
    "del",
    "delete",
    "divide",
    "down",
    "end",
    "enter",
    "esc",
    "escape",
    "execute",
    "f1",
    "f10",
    "f11",
    "f12",
    "f13",
    "f14",
    "f15",
    "f16",
    "f17",
    "f18",
    "f19",
    "f2",
    "f20",
    "f21",
    "f22",
    "f23",
    "f24",
    "f3",
    "f4",
    "f5",
    "f6",
    "f7",
    "f8",
    "f9",
    "final",
    "fn",
    "hanguel",
    "hangul",
    "hanja",
    "help",
    "home",
    "insert",
    "junja",
    "kana",
    "kanji",
    "launchapp1",
    "launchapp2",
    "launchmail",
    "launchmediaselect",
    "left",
    "modechange",
    "multiply",
    "nexttrack",
    "nonconvert",
    "num0",
    "num1",
    "num2",
    "num3",
    "num4",
    "num5",
    "num6",
    "num7",
    "num8",
    "num9",
    "numlock",
    "pagedown",
    "pageup",
    "pause",
    "pgdn",
    "pgup",
    "playpause",
    "prevtrack",
    "print",
    "printscreen",
    "prntscrn",
    "prtsc",
    "prtscr",
    "return",
    "right",
    "scrolllock",
    "select",
    "separator",
    "shift",
    "shiftleft",
    "shiftright",
    "sleep",
    "space",
    "stop",
    "subtract",
    "tab",
    "up",
    "volumedown",
    "volumemute",
    "volumeup",
    "win",
    "winleft",
    "winright",
    "yen",
    "command",
    "option",
    "optionleft",
    "optionright",
]

reCAPTCHA_js = """
    // 1️⃣ Get the reCAPTCHA iframe
    let iframe = document.querySelector("iframe[title='reCAPTCHA']");
    if (!iframe) {
        console.log("reCAPTCHA iframe not found");
        return clickableElementsInfo;
    }
    let iframeRect = iframe.getBoundingClientRect();
    // 2️⃣ Access iframe content
    let iframeDocument = iframe.contentWindow.document;

    // 3️⃣ Get all elements inside the iframe
    allElements = Array.from(iframeDocument.querySelectorAll("*"));

    // 4️⃣ Filter out reCAPTCHA checkbox
    let recaptchaElements = allElements.filter(element => {
        try {
            return element.classList.contains("recaptcha-checkbox");
        } catch (error) {
            return false;
        }
    });

    // 5️⃣ Process matching elements
    recaptchaElements.forEach(element => {
        try {
            const rect = element.getBoundingClientRect();
            clickableElementsInfo.push({
                id: 1000000,
                type: element.getAttribute("type"),
                text: "Verification box",
                bbox: [
                    rect.left + iframeRect.left,  // X coordinate
                    rect.top + iframeRect.top,    // Y coordinate
                    rect.right + iframeRect.left, // Right X coordinate
                    rect.bottom + iframeRect.top  // Bottom Y coordinate
                ]
            });
        } catch (error) {
            console.error("Error processing element:", error);
        }
    });
"""

RESOLUTIONS = {
    "resolutions": [
        (1280, 720),  # 720P
        (1920, 1080),  # 1080P
        (2560, 1440),  # 2K
        (3840, 2160),  # 4K
        (2560, 1600)  # Common widescreen resolution
    ],
    "weights": [
        0.5,
        2,
        3,
        2,
        3
    ]
}

DEVICE_PIXEL_RATIOS = {
    "ratios": [  # From 0.9 to 1.6
        1.4,
        1.5,  # Larger version
        1.6,
        1.7,
        1.8,
        1.9,
        2.0,  # Smaller version
        2.1
    ],
    "weights": [
        0.5,
        1,
        1,
        1,
        1,
        1,
        1,
        0.5
    ]
}

helper_content = """
# Web Trajectory Collection System User Guide

## Introduction

This system is used for collecting web browsing trajectory data. Development time was limited, so please contact the administrator promptly if you encounter any issues.

## Basic Process

1. **Launch Browser** - Start the headless browser
2. **Start Collection** - Enter the starting URL and query instruction to lock the browser and begin collection
3. **Execute Operations x n** - Select a **normal operation type** in the input box, enter the **element ID** and **operation content** as needed, optionally enter the current step instruction, and click the normal operation button. **Note: There are two ways to parse element IDs, choose either one. The first method is to enter the element ID in the input box; the second method is to directly click on the position you want to select in the image. The backend will automatically parse the coordinates and return them to the frontend, attempting to match the closest element. The second method is recommended!**
4. **End Collection** - Enter the **termination operation type** and **operation content** in the input box, and click the termination operation button

## ⭐Operation Types

### Normal Operations

- **click**: Left-click an element
  - **Element ID**: Must be an integer
  - **Operation Content**: Not used
- **doubleClick**: Double-click an element, same as above
- **rightClick**: Right-click an element, same as above
- **moveTo**: Move the mouse to the element position, same as above
- **dragTo**: Drag the mouse from the current position to the element position, same as above
- **write**: Input text in a text box
  - **Element ID**: Not used
  - **Operation Content**: Must fill in the input content, e.g., "Today's Shanghai weather"
- **swipe**: Scroll the page
  - **Element ID** is optional, indicating the starting position of scrolling, can be used for scrolling sub-scrollbars; by default, the main page is scrolled
  - **Operation Content** is optional, fill in scroll direction (up/down/left/right). Note that "up" means scroll down, "down" means scroll up, and the same applies to left and right, which may be contrary to normal understanding. Default is "up"
  - Scroll distance is fixed, no need to set manually
- **wait**: Wait for a specified number of seconds
  - **Operation Content**: Fill in the number of seconds to wait, e.g., 1/2/3..., default is 3
- **press**: Press and release a single key
  - **Operation Content**: Must fill in the key name, e.g., enter/pageup/pagedown/a/1. If unsure about the key name format, please refer to Playwright's KeyList, otherwise there may be no response
- **hotkey**: Press and release combination keys in reverse order
  - **Operation Content**: Must fill in multiple key names, separated by spaces, e.g., ctrl c/ctrl v/alt a delete. If unsure about the key name format, please refer to Playwright's KeyList, otherwise there may be no response
- **open_url**: Open a specified URL
  - **Operation Content**: Must fill in the URL, e.g., https://bilibili.com
- **response**: Answer task questions. Note that for tasks requiring answers, use this operation. Ensure there is only one such operation per trajectory, and it's best to appear just before the terminate operation
  - **Operation Content**: Fill in the answer to the task question

### Termination Operations

- **success**: Mark the task as successfully completed
  - **Operation Content**: Optional, generally can be empty, use **response** to answer questions
- **fail**: Mark the task as failed
  - **Operation Content**: Optional, fill in the reason for task failure

## Reference Tasks
The collapsible boxes below list WebArena's single-site tasks for each website, excluding those identical to WebArena-Lite to ensure test data is not leaked. You can construct similar tasks based on the task templates (try to ensure they can be completed) or directly use tasks not included in WebArena-Lite. The starting URL can be used or not; navigating from the site's homepage can increase trajectory complexity.

JSON structure as follows:
```json
{
    "start_url": {
        "task_template": ["task1", "task2"]
    }
}
```

}

## Tips

- Please be sure to log in with your full real name for easier data tracking
- If you don't want to continue collecting the current trajectory, you can click "Reset Browser" to clear the current trajectory information and reset the browser
- If you encounter freezing, operation log errors, or similar issues, please reopen or refresh the current tab
- Termination operations will automatically save the trajectory and reset the session
- Currently, there is no page provided to view the collected data; lab members can access 49 standalone node to check
- The current browser engine does not support video playback

"""

if __name__ == "__main__":
    print(is_white_screenshot("data/img/27a12b5377f676eb4b78edc0d8fad1e7_1740038921728_SGzIVOLT_draw.png"))