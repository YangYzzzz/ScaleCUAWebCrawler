#!/bin/bash

# 获取 Conda 基路径
HOSTCONDA_DIR=$(conda info --base)
PYTHON="${CONDA_PREFIX}/bin/python"

# 开启调试模式
set -x

# 运行 Docker 容器
docker run -it --rm --name selenium-chrome \
    --shm-size=20g \
    --user root \
    --ulimit nofile=32768 \
    --network host \
    -e PYTHON="${PYTHON}" \
    -v "${HOSTCONDA_DIR}:${HOSTCONDA_DIR}" \
    -v "${PWD}:${PWD}" \
    -w "${PWD}" \
    selenium/standalone-chrome:133.0-20250222 bash -c '
        ${PYTHON} url_2_data_process.py \
            --url_list_path url_folder/demo_url.json \
            --driver_path "$(which chromedriver)" \
            --num_worker 1 \
            --max_url 1 \
            --traj_per_url 10 \
            --max_depth 10
    '