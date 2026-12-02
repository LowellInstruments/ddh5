#!/bin/bash
touch /home/acbotics/BONE3
sudo systemctl stop NetworkManager
bash /home/acbotics/adhoc_client.sh
bash /home/acbotics/run.sh &

