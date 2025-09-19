find_clickable_elements_js_code = """
    try {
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

            // 过滤掉 `null`、`undefined` 和空字符串，并去除多余空格
            let filteredTextMap = Object.fromEntries(
                Object.entries(textMap)
                    .filter(([_, text]) => text && text.trim()) // 过滤非空文本
                    .map(([key, text]) => [key, text.trim().replace(/\s{2,}/g, " ")]) // 去除多余空格
            );

            return filteredTextMap;
        }


        // 统一的筛选代码
        function isValid(element) {
            const rect = element.getBoundingClientRect();
            // 判断大小与可见性
            const isVisible = rect.width > 5 && rect.height > 5 && 
                                      rect.top >= 0 && rect.left >= 0 &&
                                      rect.bottom <= window.innerHeight && rect.right <= window.innerWidth;
            if (!isVisible) {
                return false;
            }

            // 判断 CSS 隐藏
            const style = window.getComputedStyle(element);
            if (style.display === "none" || style.visibility === "hidden" || element.hasAttribute("disabled")) {
                return false;
            }

            // 判断是否在顶层
            const centerX = rect.left + rect.width / 2;
            const centerY = rect.top + rect.height / 2;
            const topElement = document.elementFromPoint(centerX, centerY);
            let elementText = getElementText(element);
            let topElementText = getElementText(topElement);
            if (isFatherOrSameElement(topElement, element)) {
               return true;
            }
            return false;
        };

        function getPointerElements() {
            let allElements = Array.from(document.querySelectorAll('*'));

            return allElements.filter(element => {
                try {
                    let hasPointer = window.getComputedStyle(element).cursor === "pointer";
                    let canClickFlag = isValid(element);
                    return hasPointer && canClickFlag;
                } catch (error) {
                    console.error("Error checking cursor:", error);
                    return false;
                }
            });
        };

        function getClickableEvidenceElements() {
            let allElements = Array.from(document.querySelectorAll('*'));

            return allElements.filter(element => {
                try {
                    let tagName = element.tagName.toLowerCase();
                    let roleAttr = element.getAttribute("role");

                    let hasClickableEvidence = (
                        ["a", "button", "select", "textarea", "option", "input"].includes(tagName) ||
                        element.hasAttribute("onclick") ||
                        (roleAttr && ["button", "option", "tab"].includes(roleAttr.toLowerCase()))
                    );

                    let canClickFlag = isValid(element);

                    return hasClickableEvidence && canClickFlag;
                } catch (error) {
                    console.error("Error filtering element:", error);
                    return false;
                }
            });
        }

        // 获取最大的pointer元素, 避免属性传播
        function filterTopLevelElements(elements) {
            return elements.filter(element => 
                !elements.some(other => other !== element && other.contains(element))
            );
        };

        // 判断A元素是否为B元素的子元素或同元素
        function isFatherOrSameElement(element, fatherElement) {
            let simpleElementText = element.textContent || "";
            let simpleFatherElementText = fatherElement.textContent || ""; 
            if (
                fatherElement === element || fatherElement.contains(element) 
                    || (simpleElementText !== "" && (simpleFatherElementText == simpleElementText || simpleFatherElementText.includes(simpleElementText)))
            ) {
                return true;
            }
            return false;
        };


        function findClickableElements() {
            let clickableElements = getClickableEvidenceElements();

            // 获取 pointer 元素并筛选出父级元素避免传播
            let pointerElements = getPointerElements();
            pointerElements = filterTopLevelElements(pointerElements);

            // 根据当前可点击元素对 pointer 元素进行一遍筛选
            pointerElements = pointerElements.filter(pointerElement => 
                !clickableElements.some(
                    clickableElement => isFatherOrSameElement(pointerElement, clickableElement) 
                        || isFatherOrSameElement(clickableElement, pointerElement) 
                )
            );
            clickableElements = [...clickableElements, ...pointerElements];

            // 筛选出可点击的最大子元素
            /* clickableElements = clickableElements.filter(element => 
                !clickableElements.some(other => other !== element && other.contains(element))
            ); */

            // 筛选出可点击的最小子元素, 但里面还会包着更小的元素
            /* clickableElements = clickableElements.filter(element => 
               !clickableElements.some(other => other !== element && element.contains(other))
            ); */

            // 筛选出大元素，范围内元素 与 顶层元素
            let curIndex = 0;
            let clickableElementsInfo = [];

            clickableElements.forEach((element, index) => {
                try {
                    const rect = element.getBoundingClientRect();
                    let elementText = getElementText(element); // 现在是字典
                    let tagName = element.tagName.toLowerCase();

                    let elementInfo = {
                        id: curIndex,
                        type: element.getAttribute("type"),
                        bbox: [rect.left, rect.top, rect.right, rect.bottom],
                        tag: tagName
                    };

                    Object.assign(elementInfo, elementText);
                    clickableElementsInfo.push(elementInfo);
                    curIndex = curIndex + 1;
                } catch (error) {
                    console.error("Error processing element:", error);
                }
            });

            return {
                filteredClickableElementsInfo: clickableElementsInfo,
                filteredClickableElements: clickableElements
            };
        }

        return findClickableElements();
    } catch (error) {
        console.error("Error in main JS execution:", error);
        // 返回错误信息而不是null
        return { error: error.toString(), filteredClickableElementsInfo: [], filteredClickableElements: [] };
    }
"""

find_video_elements_js_code = """
    try {
        function isFatherOrSameElement(element, fatherElement) {
            let simpleElementText = element.textContent || "";
            let simpleFatherElementText = fatherElement.textContent || "";
            console.log("视频" + simpleElementText + " " + simpleFatherElementText);
            if (
                fatherElement === element || fatherElement.contains(element) 
                    || (simpleElementText !== "" && (simpleFatherElementText == simpleElementText || simpleFatherElementText.includes(simpleElementText)))
            ) {
                return true;
            }
            return false;
        };
    
        // 统一的筛选代码
        function isValid(element) {
            const rect = element.getBoundingClientRect();
            // 判断大小与可见性
            const isVisible = rect.width > 5 && rect.height > 5 && 
                                      rect.top >= 0 && rect.left >= 0 &&
                                      rect.bottom <= window.innerHeight && rect.right <= window.innerWidth;
            if (!isVisible) {
                return false;
            }

            // 判断 CSS 隐藏样式
            const style = window.getComputedStyle(element);
            if (style.display === "none" || style.visibility === "hidden" || element.hasAttribute("disabled") || style.opacity === 0) {
                return false;
            }

            // 判断是否在顶层
            const centerX = rect.left + rect.width / 2;
            const centerY = rect.top + rect.height / 2;
            const topElement = document.elementFromPoint(centerX, centerY);
            if (isFatherOrSameElement(topElement, element)) {
               return true;
            }
            return false;
        };
    
        function findVideoElement() {
            let videos = Array.from(document.querySelectorAll('video'));
            return videos.filter(video => isValid(video));
        }
    
        return findVideoElement();
    } catch (error) {
        console.error("Error finding video elements:", error);
        return { error: error.toString(), videos: [] };
    }
"""

find_all_elements_js_code = """
    try {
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

            // 过滤掉 `null`、`undefined` 和空字符串，并去除多余空格
            let filteredTextMap = Object.fromEntries(
                Object.entries(textMap)
                    .filter(([_, text]) => text && text.trim()) // 过滤非空文本
                    .map(([key, text]) => [key, text.trim().replace(/\\s{2,}/g, " ")]) // 去除多余空格
            );

            return filteredTextMap;
        }


        // 判断是否过小或在边界之外
        function isValid(element) {
            const rect = element.getBoundingClientRect();
            // 判断大小与可见性
            const isVisible = rect.width > 5 && rect.height > 5 && 
                                      rect.top >= 0 && rect.left >= 0 &&
                                      rect.bottom <= window.innerHeight && rect.right <= window.innerWidth;
            if (!isVisible) {
                return false;
            }
            
            // 判断 CSS 隐藏样式
            const style = window.getComputedStyle(element);
            if (style.display === "none" || style.visibility === "hidden" || element.hasAttribute("disabled") || style.opacity === 0) {
                return false;
            }
            
            return true;
        };
        
        // 判断是否被遮挡
        function isActive(element) {
            const rect = element.getBoundingClientRect();
            const centerX = rect.left + rect.width / 2;
            const centerY = rect.top + rect.height / 2;
            const topElement = document.elementFromPoint(centerX, centerY);
            let elementText = getElementText(element);
            let topElementText = getElementText(topElement);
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
                    console.error("Error checking cursor:", error);
                    return false;
                }
            });
        };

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
                    console.error("Error filtering element:", error);
                    return false;
                }
            });
        }

        // 获取最大的pointer元素, 避免属性传播
        function filterTopLevelElements(elements) {
            return elements.filter(element => 
                !elements.some(other => other !== element && other.contains(element))
            );
        };

        // 判断A元素是否为B元素的子元素或同元素
        function isFatherOrSameElement(element, fatherElement) {
            let simpleElementText = element.textContent || "";
            let simpleFatherElementText = fatherElement.textContent || ""; 
            if (
                fatherElement === element || fatherElement.contains(element) 
                    || (simpleElementText !== "" && (simpleFatherElementText == simpleElementText || simpleFatherElementText.includes(simpleElementText)))
            ) {
                return true;
            }
            return false;
        };

        // 获取OCR文本元素 - 可见且包含文本但不可点击的元素
        function getOCRTextElements(clickableElements) {
            let allElements = Array.from(document.querySelectorAll('*'));

            // 1. 首先筛选出符合条件的文本元素
            let textElements = allElements.filter(element => {
                try {
                    // 检查元素是否有可见文本内容
                    let text = element.innerText?.trim() || "";
                    if (text.length === 0) return false;

                    // 排除script, style等标签
                    let tagName = element.tagName.toLowerCase();
                    if (["script", "style", "noscript", "meta", "link", "head"].includes(tagName)) {
                        return false;
                    }

                    // 必须是有效可见元素
                    if (!isValid(element)) return false;

                    // 排除已知可点击元素
                    if (clickableElements.some(clickable => clickable === element)) {
                        return false;
                    }

                    // 必须有足够的文本价值(排除只有一个符号或数字的元素)
                    if (text.length < 1) {
                        return false;
                    }

                    return true;
                } catch (error) {
                    console.error("Error checking text element:", error);
                    return false;
                }
            });
            
            // 筛选出最小的子元素
            return textElements.filter(element => 
               !textElements.some(other => other !== element && element.contains(other))
            );
        }
        
        // 获取Panel大框型元素 attribute: panel(*), clickable: false, deprecated: true, active: dynamic, focusable: dynamic. TODO: 如何确定就是大框呢？
        function getPanelElements(clickableElements, ocrTextElements) {
            // 获取所有的 div 和 span 元素
            let allElements = Array.from(document.querySelectorAll('div, span'));
        
            // 筛选出符合条件的元素
            let filteredElements = allElements.filter(element => {
                try {
                    // 检查元素是否有效
                    if (!isValid(element)) return false;
        
                    // 检查元素是否在 clickableElements 或 ocrElements 中
                    if (clickableElements.includes(element) || ocrTextElements.includes(element)) {
                        return false;
                    }
        
                    return true;
                } catch (error) {
                    console.error("Error checking element:", error);
                    return false;
                }
            });
        
            // 返回所有符合条件的元素
            return filteredElements;
        }

        
        // 获取媒体元素
        function getMediaElements() {
            // 查找所有img, video, audio元素
            let mediaSelectors = 'img, video, audio';
            let mediaElements = Array.from(document.querySelectorAll(mediaSelectors));

            // 筛选有效且非点击元素
            return mediaElements.filter(element => {
                if (!isValid(element)) return false;
                return true;
            });
        }

        // 专门匹配图标元素
        function getIconElements() {
            // 1. 获取所有 class="icon" 的元素
            let iconElements = Array.from(document.querySelectorAll('.icon'));
        
            // 2. 过滤掉 `clickableElements` 中的元素
            return iconElements.filter(element => {
                if (!isValid(element)) return false;
                    return true;
                }
            );
        }
        
        function findAllElements() {
            // 1. 获取所有可点击元素
            let clickableElements = getClickableEvidenceElements();

            // 2. 获取指针样式元素并筛选
            let pointerElements = getPointerElements();
            pointerElements = filterTopLevelElements(pointerElements);

            // 3. 根据当前可点击元素对pointer元素进行筛选
            pointerElements = pointerElements.filter(pointerElement => 
                !clickableElements.some(
                    clickableElement => isFatherOrSameElement(pointerElement, clickableElement) 
                        || isFatherOrSameElement(clickableElement, pointerElement) 
                )
            );
            clickableElements = [...clickableElements, ...pointerElements];

            // 4. 获取OCR文本元素(非可点击)
            let ocrTextElements = getOCRTextElements(clickableElements);
            
            // 4.5 获取Panel元素(大框，非可点击)
            let panelElements = getPanelElements(clickableElements, ocrTextElements);
            
            // 5. 获取媒体元素(非可点击)
            let mediaElements = getMediaElements();
            
            // 5.5 获取ICON元素
            let iconElements = getIconElements();
            
            // 6. 合并所有非可点击元素
            let nonClickableElements = [...ocrTextElements, ...mediaElements, ...iconElements];

            // 7. 准备返回数据
            let curIndex = 0;
            let nonClickableElementsInfo = [];
            let clickableElementsInfo = [];
            let panelElementsInfo = [];
            // 处理可点击元素
            clickableElements.forEach((element) => {
                try {
                    const rect = element.getBoundingClientRect();
                    let elementText = getElementText(element); // 现在是字典
                    let tagName = element.tagName.toLowerCase();
                    let attribute = tagName === "button" ? "button" : (tagName === "a" ? "hyperlink" : "other");
                    
                    let elementInfo = {
                        id: curIndex,
                        type: element.getAttribute("type"),
                        bbox: [rect.left, rect.top, rect.right, rect.bottom],
                        tag: tagName,
                        clickable: true,
                        attribute: attribute,
                        active: isActive(element)
                    };

                    Object.assign(elementInfo, elementText);
                    clickableElementsInfo.push(elementInfo);
                    curIndex++;
                } catch (error) {
                    console.error("Error processing clickable element:", error);
                }
            });

            // 处理非可点击元素
            nonClickableElements.forEach((element) => {
                try {
                    const rect = element.getBoundingClientRect();
                    let elementText = getElementText(element);
                    let tagName = element.tagName.toLowerCase();
                    let attribute = tagName === "img" ? "image" : (tagName === "video" ? "video" : 
                                (tagName === "audio" ? "audio" : (element.classList.contains("icon") ? "icon" : "text")));
                    let elementInfo = {
                        id: curIndex,
                        type: element.getAttribute("type"),
                        bbox: [rect.left, rect.top, rect.right, rect.bottom],
                        tag: tagName,
                        clickable: false,
                        attribute: attribute,
                        active: isActive(element)
                    };

                    Object.assign(elementInfo, elementText);
                    nonClickableElementsInfo.push(elementInfo);
                    curIndex++;
                } catch (error) {
                    console.error("Error processing non-clickable element:", error);
                }
            });
            
            // 处理新增的 Panel 元素
            panelElements.forEach((element) => {
                try {
                    const rect = element.getBoundingClientRect();
                    let elementText = getElementText(element);
                    let tagName = element.tagName.toLowerCase();
                    let elementInfo = {
                        id: curIndex,
                        type: element.getAttribute("type"),
                        bbox: [rect.left, rect.top, rect.right, rect.bottom],
                        tag: tagName,
                        clickable: false,
                        attribute: "panel",
                        active: isActive(element)
                    };

                    Object.assign(elementInfo, elementText);
                    panelElementsInfo.push(elementInfo);
                    curIndex++;
                } catch (error) {
                    console.error("Error processing non-clickable element:", error);
                }
            });
            
            // 最终整理
            let allElementsInfo = [...clickableElementsInfo, ...nonClickableElementsInfo, ...panelElementsInfo];
            let allElements = [...clickableElements, ...nonClickableElements, ...panelElements];
            
            return {
                allElementsInfo: allElementsInfo,
                allElements: allElements
            };
        }

        return findAllElements();
    } catch (error) {
        console.error("Error in main JS execution:", error);
        // 返回错误信息而不是null
        return { 
            error: error.toString(), 
            elementsInfo: [], 
            clickableElements: [], 
            nonClickableElements: [] 
        };
    }
"""