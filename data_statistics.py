import json
import os
import shutil
import stat
from tqdm import tqdm
import argparse


def force_remove_readonly(func, path, excinfo):
    os.chmod(path, stat.S_IRWXU)  # 修改权限
    func(path)  # 重新尝试删除


def clean_and_statistics_metrics(root_dir):
    if not os.path.exists(root_dir):
        print(f'不存在nvme目录: {root_dir}!')
        return

    sub_domain_dirs = [os.path.join(root_dir, d) for d in os.listdir(root_dir) if os.path.isdir(os.path.join(root_dir, d))]
    print(sub_domain_dirs)
    total_trajectories = 0
    total_steps = 0
    total_eles = 0
    for sub_domain_dir in tqdm(sub_domain_dirs):
        traj_dirs = [os.path.join(sub_domain_dir, t) for t in os.listdir(sub_domain_dir)]
        for traj_dir in traj_dirs:
            traj_file = os.path.join(traj_dir, "trajectory.json")
            if os.path.exists(traj_file):
                total_trajectories += 1
                with open(traj_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    num_trajectories = len(data.get("trajectory", []))
                    total_steps += num_trajectories
                ele_dir = os.path.join(traj_dir, "objects")
                ele_files = [os.path.join(ele_dir, ele_file) for ele_file in os.listdir(ele_dir)]
                for ele_file in ele_files:
                    with open(ele_file, "r", encoding="utf-8") as f:
                        data = json.load(f)
                        num_elements = len(data)
                        total_eles += num_elements

            else:
                shutil.rmtree(traj_dir, onerror=force_remove_readonly)
                continue

    if total_trajectories > 0:
        print(f"Total trajectories: {total_trajectories}, total steps: {total_steps}, total elements: {total_eles} "
              f"average steps per trajectory: {total_steps / total_trajectories}")

def count_trajectories_and_images(root_dir):
    result = []

    for site_name in os.listdir(root_dir):
        site_path = os.path.join(root_dir, site_name)
        if not os.path.isdir(site_path):
            continue

        traj_count = 0
        img_count = 0

        for item in os.listdir(site_path):
            traj_path = os.path.join(site_path, item)
            if os.path.isdir(traj_path) and item.startswith("trajectory_"):
                traj_count += 1
                img_folder = os.path.join(traj_path, "img")
                if os.path.isdir(img_folder):
                    for file in os.listdir(img_folder):
                        if file.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")):
                            img_count += 1

        result.append({
            "name": site_name,
            "traj_num": traj_count,
            "img_num": img_count
        })

    print(result)
    with open("test/sub_stat.json", "w", encoding='utf-8') as f:
        json.dump(result, f, indent=4)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Web URL 2 Trajectory Data")
    # path management
    parser.add_argument('--root_dir', type=str, default="D:\AILab\Computer Use\WebCrawler\web_semi_data_v3")
    parser.add_argument('--stat_func', type=str, default="total")
    args = parser.parse_args()
    func_dict = {
        "total": clean_and_statistics_metrics,
        "sub": count_trajectories_and_images
    }
    func_dict[args.stat_func](args.root_dir)
