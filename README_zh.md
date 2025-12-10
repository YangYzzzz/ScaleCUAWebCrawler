# 中文版采集脚本说明

1. 该平台是一个动作离散化的采集工具，效率是比录制视频分析动作这种采集方式要低的，但胜在数据质量绝对高。
2. 动作空间我几乎涵盖了能用得上的动作，如果对于动作空间有修改或增加则需要简单地调整代码。

## 一. 安装全部依赖
重点是安装 `pip install playwright`, 然后执行 `playwright install` 会自动下载chrome浏览器引擎。

## 二. 启动脚本
### 采集非 WebArena 网站的轨迹
1. 执行 `python web_semi_data_collection_async_gradio.py --port [your port] --root_dir [your dir to save data]`，以启动一个gradio服务
2. 根据网站内提供的用户指南完成采集即可，大致就是输入URL与用户指令，然后一步步执行动作直至任务终结，数据会自动以结构化形式保存到`root_dir`
3. 访问外网需要配置代理: `HTTP_PROXY=xxx python web_semi_data_collection_async_gradio.py --port [your port] --root_dir [your dir to save data]`

### 采集 WebArena 网站的轨迹
1. 按照ScaleCUA WebArenaLiteV2的README把所有需要的网站启动(shopping, shopping_admin, reddit, github, map)
2. 在 `util/webarena_auto_login.py` 文件中，修改下面的变量，注意端口号最好不要变(涉及playwright暴露非安全端口配置)，仅修改IP！
    ```python
    URL = {
        "SHOPPING_URL": "http://10.140.52.49:6666",
        "SHOPPING_ADMIN_URL": "http://10.140.52.49:6667/admin",
        "REDDIT_URL": "http://10.140.52.49:6668",
        "GITLAB_URL": "http://10.140.52.49:6669",
        "WIKIPEDIA_URL": "http://10.140.52.49:6670/wikipedia_en_all_maxi_2022-05/A/User:The_other_Kiwix_guy/Landing",
        "MAP_URL": "http://10.140.52.49:6671",
        "HOMEPAGE_URL": "http://10.140.52.49:6672"
    }
    ```
3. 执行 `python web_semi_data_collection_async_gradio.py --port [your port] --root_dir [your dir to save data]`，以启动一个gradio服务，此时启动时会在后台自动为你登陆好WebArena的几个网站并持久化Cookie，你可以直接以登录态为起点进行数据采集！

### 采集非 WebArena 且需要持久化用户信息的网站的轨迹
1. 将 `web_semi_data_collection_async_gradio.py` 文件 `self.user_data_dir` 变量修改为你自己的Chrome User Data Dir，Windows普遍是 `C:\Users\用户\AppData\Local\Google\Chrome\User Data` 文件夹，Linux 请自行查阅，此外推荐创建一个全新的采集数据用户，别用Default的文件夹
2. 执行 `USE_STORAGE=1 python web_semi_data_collection_async_gradio.py --port [your port] --root_dir [your dir to save data]`，以启动一个gradio服务，此时会基于你提供的用户文件夹启动，你可以提前在Chrome上登录好网站，然后使用该脚本采集(注意:同一个Chrome用户同一时间只能有一个窗口，请务必关闭已有的，该脚本才能顺利启动)！