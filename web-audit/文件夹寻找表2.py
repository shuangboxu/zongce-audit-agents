import os
import shutil

source_folder = r"D:\HuaweiMoveData\Users\xsb\Desktop\审核通过的综测文件"
target_folder = r"D:\HuaweiMoveData\Users\xsb\Desktop\表2汇总"

# 创建目标文件夹
os.makedirs(target_folder, exist_ok=True)

max_depth = 3

for root, dirs, files in os.walk(source_folder):
    # 计算当前深度
    depth = root[len(source_folder):].count(os.sep)
    if depth > max_depth:
        dirs[:] = []
        continue

    for file in files:
        if "表2" in file or "表二" in file:
            src = os.path.join(root, file)
            dst = os.path.join(target_folder, file)

            shutil.copy2(src, dst)
            print("复制:", src)

print("完成")