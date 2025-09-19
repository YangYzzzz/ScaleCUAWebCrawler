#!/bin/bash

HOSTCONDA_DIR=$(conda info --base)
PYTHON="${CONDA_PREFIX}/bin/python"
PROXY_ON="export http_proxy=10.1.8.5:23128; export no_proxy=localhost,127.0.0.1"

echo "CONDA DIR: ${HOSTCONDA_DIR}"
echo "PWD: ${PWD}"

set -x
docker run -it --rm --name selenium-chrome \
    --user root \
    --ulimit nofile=32768 \
    --network host \
    -v ${HOSTCONDA_DIR}:${HOSTCONDA_DIR} \
    -v ${PWD}:${PWD} \
    selenium/standalone-chrome:133.0-20250222 bash -c '
        eval "'"${PROXY_ON}"'" && \
        cd "'"${PWD}"'" && \
        exec bash
    '


