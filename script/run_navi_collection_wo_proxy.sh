HOSTCONDA_DIR=$(conda info --base)
PYTHON="${CONDA_PREFIX}/bin/python"
ROOT_DIR="/nvme/liqingyun/web_semi_traj_data" # 请修改为你自己的根目录
# 测试WebArena应该不用配代理，但后续采集轨迹时应当需要配置代理
docker run -it --rm \
    --name web_semi_traj_gradio \
    --ipc=host \
    --net=host \
    -e PYTHON="${PYTHON}" \
    -e ROOT_DIR="${ROOT_DIR}" \
    -v "${PWD}:${PWD}" \
    -v "${HOSTCONDA_DIR}:${HOSTCONDA_DIR}" \
    -v "${ROOT_DIR}:${ROOT_DIR}" \
    -w "${PWD}" \
    mcr.microsoft.com/playwright/python:v1.50.0-jammy \
    bash -c '
        ${PYTHON} web_semi_data_collection_gradio.py \
            --port 9980 \
            --root_dir ${ROOT_DIR}
    '