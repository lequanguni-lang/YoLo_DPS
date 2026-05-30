@echo off
echo --- Git Add --- > push_final_log.txt
git add . >> push_final_log.txt 2>&1
echo --- Git Commit --- >> push_final_log.txt
git commit -m "Final fixes for JSON error and Render optimization" >> push_final_log.txt 2>&1
echo --- Git Push Force --- >> push_final_log.txt
git push origin main --force >> push_final_log.txt 2>&1
echo --- Done --- >> push_final_log.txt
