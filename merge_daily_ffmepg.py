import argparse
import logging
import os
import re
import subprocess
from datetime import datetime, timedelta

# 设置日志配置为INFO级别
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')


def extract_date_from_filename(file_name):
    """从文件名中提取日期（YYYYMMDD），支持两种格式"""
    match1 = re.search(r"_\d{8}", file_name)
    match2 = re.search(r"^\d{8}", file_name)
    matches = [m for m in [match1, match2] if m]
    if matches:
        date_str = matches[0].group().lstrip("_")
        return date_str[:8]
    return None


def extract_time_range_from_filename(file_name):
    """从文件名中提取时间范围（start_time, end_time）"""
    match1 = re.search(r"_([0-9]{14})_([0-9]{14})", file_name)
    match2 = re.search(r"^([0-9]{14})_([0-9]{14})", file_name)
    if match1:
        return match1.group(1), match1.group(2)
    elif match2:
        return match2.group(1), match2.group(2)
    return None, None


def extract_start_time_from_filename(file_name):
    """从文件名中提取14位时间戳（YYYYMMDDHHMMSS），用于排序"""
    match1 = re.search(r"_(\d{14})_", file_name)
    match2 = re.search(r"^\d{14}", file_name)
    matches = [m for m in [match1, match2] if m]
    if matches:
        return matches[0].group(1) if match1 else matches[0].group()
    return None


def load_merged_dates(output_folder):
    """从 .merged.log 文件中读取已合并的日期"""
    log_file = os.path.join(output_folder, ".merged.log")
    merged_dates = set()
    if os.path.exists(log_file):
        with open(log_file, 'r') as f:
            for line in f:
                line = line.strip()
                if re.fullmatch(r"\d{8}", line):  # 确保是8位数字
                    merged_dates.add(line)
    return merged_dates


def save_merged_date(output_folder, date_str):
    """将合并成功的日期写入日志"""
    log_file = os.path.join(output_folder, ".merged.log")
    with open(log_file, 'a') as f:
        f.write(f"{date_str}\n")


def merge_videos(input_folder, output_folder, delete_old_videos):
    logging.info(f"Starting video merging process..., input is {input_folder}")

    # 确保输出目录存在
    if not os.path.exists(output_folder):
        os.makedirs(output_folder)
        logging.info(f"Created output directory at {output_folder}")

    # 加载已合并的日期
    merged_dates = load_merged_dates(output_folder)
    logging.info(f"Already merged dates: {sorted(merged_dates)}")

    # 收集需要合并的视频
    videos_to_merge = {}  # {date_str: (video_paths, earliest_start, latest_end)}
    today_date = datetime.now().date()

    for file_name in os.listdir(input_folder):
        if file_name.endswith(('.mp4', '.avi', '.mov')):
            key = extract_date_from_filename(file_name)
            if not key:
                continue

            try:
                current_file_date = datetime.strptime(key, "%Y%m%d").date()
            except ValueError:
                continue

            # 跳过今天的视频
            if current_file_date == today_date:
                logging.info(f"Skipping today's video {file_name}")
                continue

            # 如果已合并过，跳过
            if key in merged_dates:
                logging.info(f"Skip merged video {file_name}, already processed.")
                continue

            # 提取时间范围
            start_time, end_time = extract_time_range_from_filename(file_name)
            if not start_time or not end_time:
                logging.warning(f"Could not extract time range from {file_name}, skipping.")
                continue

            # 构建视频路径
            video_path = os.path.join(input_folder, file_name)
            if key in videos_to_merge:
                existing_paths, existing_earliest, existing_latest = videos_to_merge[key]
                new_earliest = min(start_time, existing_earliest)
                new_latest = max(end_time, existing_latest)
                videos_to_merge[key] = (existing_paths + [video_path], new_earliest, new_latest)
            else:
                videos_to_merge[key] = ([video_path], start_time, end_time)

    # 按时间戳排序
    for key, (video_paths, earliest_start, latest_end) in videos_to_merge.items():
        sorted_video_paths = sorted(
            video_paths,
            key=lambda x: extract_start_time_from_filename(os.path.basename(x))
        )
        videos_to_merge[key] = (sorted_video_paths, earliest_start, latest_end)
        logging.info(f"Sorted video paths for date {key}: {sorted_video_paths}")

    # 合并视频
    for key, (video_paths, earliest_start, latest_end) in videos_to_merge.items():
        logging.info(f"Merging videos for date {key}...")
        tmp_file = os.path.join(output_folder, f"tmp_{key}.txt")
        start_time_str = earliest_start[8:]  # 提取时间部分（HHMMSS）
        end_time_str = latest_end[8:]
        output_path = os.path.join(output_folder, f"{key}_{start_time_str}-{end_time_str}.mp4")

        try:
            # 生成临时文件
            with open(tmp_file, 'w') as f:
                for path in video_paths:
                    f.write(f"file '{path}'\n")

            # 执行FFmpeg合并
            cmd = f"ffmpeg -f concat -safe 0 -i {tmp_file} -c copy {output_path}"
            subprocess.run(cmd, shell=True, check=True)
            logging.info(f"Merged video saved to {output_path}")

            # 记录已合并的日期
            save_merged_date(output_folder, key)
            merged_dates.add(key)

        except subprocess.CalledProcessError as e:
            logging.error(f"Failed to merge videos for {key}: {e}")
        finally:
            if os.path.exists(tmp_file):
                os.remove(tmp_file)
                logging.info(f"Temporary file {tmp_file} deleted")

    # 删除一个月前的旧视频（跳过已合并的）
    if delete_old_videos:
        logging.info("Cleaning up videos older than a month...")
        months_ago = datetime.now() - timedelta(days=30)
        for file_name in os.listdir(output_folder):
            if file_name == ".merged.log":
                continue  # 跳过日志文件
            if file_name.endswith(('.mp4', '.avi', '.mov')):
                key = extract_date_from_filename(file_name)
                if not key or key in merged_dates:
                    continue  # 跳过已合并的视频

                try:
                    file_date = datetime.strptime(key, "%Y%m%d")
                    if file_date < months_ago:
                        video_path = os.path.join(output_folder, file_name)
                        os.remove(video_path)
                        logging.info(f"Deleted old video: {video_path}")
                except (ValueError, TypeError):
                    logging.warning(f"Invalid date format in file name: {file_name}")

    logging.info("Video merging process completed.")


def main():
    parser = argparse.ArgumentParser(description="Merge videos with the same prefix using ffmpeg.")
    parser.add_argument("--input", type=str, help="Input folder path containing videos", required=True)
    parser.add_argument("--output", type=str, help="Output folder path for merged videos", required=True)
    parser.add_argument("--delete-old-videos", action="store_true", help="Delete videos older than one month")
    args = parser.parse_args()

    merge_videos(args.input, args.output, args.delete_old_videos)


if __name__ == "__main__":
    main()