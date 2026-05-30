@echo off
echo --- Git Remote --- > git_log.txt
git remote -v >> git_log.txt 2>&1
echo --- Git Status --- >> git_log.txt
git status >> git_log.txt 2>&1
echo --- Git Add --- >> git_log.txt
git add . >> git_log.txt 2>&1
echo --- Git Commit --- >> git_log.txt
git commit -m "Update fixes to GitHub" >> git_log.txt 2>&1
echo --- Git Push --- >> git_log.txt
git push origin main >> git_log.txt 2>&1
echo --- Done --- >> git_log.txt
