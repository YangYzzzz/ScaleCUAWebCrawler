#!/bin/bash

# 获取 Conda 基路径
HOSTCONDA_DIR=$(conda info --base)
PYTHON="${CONDA_PREFIX}/bin/python"
ROOT_DIR="/nvme/liqingyun/web_data/"
# 开启调试模式
set -x

# 运行 Docker 容器
docker run -it --rm --name selenium-chrome-webarena \
    --shm-size=20g \
    --user root \
    --ulimit nofile=32768 \
    --network host \
    -e PYTHON="${PYTHON}" \
    -v "${HOSTCONDA_DIR}:${HOSTCONDA_DIR}" \
    -v "${PWD}:${PWD}" \
    -v "${ROOT_DIR}:${ROOT_DIR}" \
    -w "${PWD}" \
    selenium/standalone-chrome:133.0-20250222 bash -c '
        ${PYTHON} url_2_data_process.py \
            --root_dir ./web_data \
            --url_list_path url_folder/web_arena_urls.json \
            --driver_path "$(which chromedriver)" \
            --num_worker 1 \
            --max_url 1000000 \
            --traj_per_url 200 \
            --max_depth 5 \
    '