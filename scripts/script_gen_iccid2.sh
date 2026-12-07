#!/usr/bin/env bash


PORT_USB=$(cat /tmp/usb_quectel_ctl)
PATH_OUT=/home/pi/li/.iccid2

if [ -f $PATH_OUT ]; then echo 'already iccid'; exit 0; fi

S_QC=$(atcom -p $PORT_USB AT+QCCID | grep CCID)
if [ $? -eq 0 ]; then echo $S_QC > $PATH_OUT; fi

