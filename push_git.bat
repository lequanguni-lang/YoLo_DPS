@echo off
echo --- Git Add Logs --- > git_log.txt
git add . >> git_log.txt 2>&1
echo --- Git Commit Logs --- >> git_log.txt
git commit -m "Update fixes and sync with remote" >> git_log.txt 2>&1
echo --- Git Pull --- >> git_log.txt
git pull origin main --rebase >> git_log.txt 2>&1
echo --- Git Push --- >> git_log.txt
git push origin main >> git_log.txt 2>&1
echo --- Done --- >> git_log.txt
