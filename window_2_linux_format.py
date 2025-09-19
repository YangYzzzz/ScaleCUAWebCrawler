import os
import json
from tqdm import tqdm

# List of field names to process (values are relative paths)
path_fields = [
    "observation", "objects", "objects", "all_objects"
]

def normalize_path(path_str):
    """Convert Windows-style paths to Linux-style paths"""
    if isinstance(path_str, str):
        return path_str.replace("\\", "/").replace("//", "/")
    return path_str

def process_trajectory_json(json_path):
    """Process a single trajectory.json file to normalize path formats"""
    try:
        with open(json_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        for observation in data['trajectory']:
            for field in path_fields:
                if field in observation and observation[field]:
                    original = observation[field]
                    normalized = normalize_path(original)
                    observation[field] = normalized

        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)

    except Exception as e:
        print(f"❌ Error processing file: {json_path} - {e}")

def windows_2_linux_format(root_dir):
    """Process all trajectory.json files in the directory structure"""
    for dir1 in tqdm(os.listdir(root_dir)):
        path1 = os.path.join(root_dir, dir1)
        if os.path.isdir(path1):
            for dir2 in os.listdir(path1):
                path2 = os.path.join(path1, dir2)
                if os.path.isdir(path2):
                    traj_path = os.path.join(path2, "trajectory.json")
                    if os.path.isfile(traj_path):
                        process_trajectory_json(traj_path)

if __name__ == "__main__":
    root_directory = "D:\\AILab\\Computer Use\\WebCrawler\\desktop_web_semi_data_v2"
    if not os.path.isdir(root_directory):
        print("❌ The provided path is not a valid directory")
    else:
        windows_2_linux_format(root_directory)