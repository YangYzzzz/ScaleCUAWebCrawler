#!/bin/bash

HOSTCONDA_DIR=$(conda info --base)
PYTHON="${CONDA_PREFIX}/bin/python"

set -x

srun -p Intern5 --job-name=web_gui_crawler \
    --gres=gpu:0 --ntasks=1 --ntasks-per-node=1 \
    --cpus-per-task=16  --kill-on-bad-exit=1 \
    --quotatype=reserved --time 365-00:00 \
    # 运行 apptainer 容器
    apptainer exec --nv \
      --env http_proxy="10.1.8.5:23128" \
      --env no_proxy="localhost,127.0.0.1" \
      --env PYTHON="${PYTHON}" \
      --bind "${HOSTCONDA_DIR}:${HOSTCONDA_DIR}" \
      --bind "${PWD}:${PWD}" \
      -w "${PWD}" \
      ./images/standalone-chrome-133-0-20250222.sif \
      bash -c '
          ${PYTHON} url_2_data_process.py \
              --url_list_path url_folder/demo_url.json \
              --driver_path "$(which chromedriver)" \
              --num_worker 1 \
              --max_url 1 \
              --traj_per_url 10 \
              --max_depth 10
      '