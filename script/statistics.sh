#!/bin/bash

subdirs=$(find web_data -mindepth 1 -maxdepth 1 -type d | wc -l)

img_files=$(find web_data -type d -name 'img' -exec find {} -type f \; | wc -l)

echo "Number of subdirectories: $subdirs"
echo "Number of files in img directories: $img_files"

if [ "$subdirs" -ne 0 ]; then
  ratio=$(echo "scale=2; $img_files / $subdirs" | bc)
  echo "Ratio (img files / subdirectories): $ratio"
else
  echo "Cannot calculate ratio: subdirectories count is zero."
fi