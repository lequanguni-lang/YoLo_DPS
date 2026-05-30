@echo off
git log -n 1 --pretty=format:"Local: %%H" > hash_check.txt
echo. >> hash_check.txt
git ls-remote origin main >> hash_check.txt 2>&1
