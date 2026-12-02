#!/bin/bash


# for redis
sudo sysctl vm.overcommit_memory=1
LC_ALL="C" redis-server &


sleep 2
export DISPLAY=:0
# python -u /home/acbotics/git/AcSonde_Topside/src/AcSonde/run_sonde.py
python -u /home/acbotics/git/AcSonde_Topside/src/AcSonde/run_sonde.py > /home/acbotics/aclog 2>&1


