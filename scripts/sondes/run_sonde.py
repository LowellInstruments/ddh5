import datetime
from ftplib import FTP
import os
import serial
from time import sleep
import threading
from io import BytesIO
import shutil
import subprocess
import tkinter
import tkinter.ttk
import sys

# added by Lowell Instruments
import redis



rd = redis.Redis('localhost', port=6379)




class StateMachine:
    BASE_DIRECTORY = "/home/acbotics/upload/"
    BOOT_COUNT_FN = "/home/acbotics/bootcount"

    def __init__(self):
        self.state_machine = {
            "INIT": self.init_state_function,
            "DISCONNECTED": self.disconnected_state_function,
            "DEFAULT": self.default_state_function,
            "RESETTING": self.resetting_state_function,
            "OFFLOAD": self.offloading_state_function,
            "NUKE": self.nuke_state_function,
            "WAIT": self.wait_state_function,
        }
        self.init_time = datetime.datetime.now()
        self.ftp = None
        self.ftp_count = 0
        self.current_files = None
        self.last_dir_num = None
        self.last_sens_num = None
        self.iridium = None
        self.sensor_parser = None
        self.DISCONNECTED_POLL_TIME = 10
        self.SERIAL_TIMEOUT = 0.1
        self.serial = serial.Serial("/dev/ttyUSB0", baudrate=115200, timeout=self.SERIAL_TIMEOUT)
        self.xfer_thread_run = False
        self.state = "INIT"
        self.status_label = None
        self.lowell_status_label = None
        self.xfer_success = False
        self.active_file_name = ""
        self.lowell_proc = None

    # def start_lowell_transfer(self):
    #     env = os.environ.copy()
    #     env["RSYNC_PASSWORD"] = "acbotics"
    #     self.lowell_proc = subprocess.Popen(["python", "/home/acbotics/acb/cli_send.py"], env=env,
    #                                         stdout=subprocess.PIPE)

    def get_lowell_status(self):
        # if self.lowell_proc is None:
        #     return ("INIT", None)
        # status = self.lowell_proc.poll()
        # if status == None:
        #     ss = None
        #     for line in iter(self.lowell_proc.stdout.readline, ""):
        #         if len(line) == 0:
        #             break
        #         ss = line
        #     return ("RUNNING", ss)
        # elif status == 0:
        #     return ("COMPLETE", None)
        # else:
        #     return ("Incomplete", None)

        # vs: 'upload', vf: '/path/to/filename.dat'
        vs = rd.get('acb:ss_gui:state')
        vs = vs.decode() if vs else 'ready'
        vf = rd.get('acb:ss_gui:upload_filename')
        vf = os.path.basename(vf.decode()) if vf else ''
        return vs, vf


    def run(self):
        while True:
            print("State is: " + self.state)
            self.state_machine[self.state]()
            if self.status_label is not None:
                self.status_label.config(text=self.state)
                if not self.state == "OFFLOAD":
                    self.active_file_name = ""
                print(self.active_file_name)
                self.file_label.config(text=self.active_file_name)

                # Lowell part
                lowell_stat = self.get_lowell_status()
                self.lowell_status_label.config(text=lowell_stat[0])
                # if not lowell_stat[0] == "Running":
                #     self.lowell_substatus_label.config(text="")
                # else:
                #     if self.lowell_stat[1] is not None:
                #         self.lowell_substatus_label.config(text=lowell_stat[1])
                self.lowell_substatus_label.config(text=lowell_stat[1])



    def nuke_acsense(self):
        self.serial.write("\r\n".encode())
        sleep(0.1)
        self.serial.write("CFG\r\n".encode())
        sleep(0.1)
        self.serial.write("NUKE I MEAN IT\r\n".encode())
        sleep(0.1)
        self.serial.write("EXIT\r\n".encode())
        # maybe_done=False
        # while True:
        #    res = self.serial.readline().decode(errors="ignore")
        #    if len(res) ==0:
        #        if maybe_done:
        #            break;
        #        sleep(1)
        #        maybe_done=True
        #    else:
        #        maybe_done=False
        #    print(res)

    def reset_acsense(self):
        self.serial.write("\r\n".encode())
        self.serial.flush()
        sleep(0.1)
        self.serial.write("?".encode())
        self.serial.flush()
        sleep(0.1)
        self.serial.write("CFG\r\n".encode())
        self.serial.flush()
        sleep(0.1)
        self.serial.write("RESET\r\n".encode())
        self.serial.flush()
        sleep(0.1)
        self.serial.flush()
        while True:
            res = self.serial.readline().decode(errors="ignore")
            if len(res) == 0:
                break
            print(res)

    def watchdog_poke(self):
        self.serial.write("\r\n".encode())
        sleep(0.1)
        self.serial.write("WDT\r\n".encode())
        self.serial.flush()

    def detect_acsense_mode(self):
        self.serial.reset_input_buffer()
        self.serial.write("\r\n?".encode())
        status = "UNKNOWN"
        for i in range(100):
            line = self.serial.readline().decode(errors="ignore")
            if len(line) == 0:
                if i == 0:
                    status = "DISCONNECTED"
                break
            if line.startswith("LOG"):
                subsystems = line.split("\t")
                if "INTADC" in subsystems:
                    status = "DEFAULT"
                    break
                elif "WDT" in subsystems:
                    status = "OFFLOAD"
                    break
                elif "NUKE" in subsystems:
                    status = "OFFLOAD_CFG"
                    break
                elif "RESET" in subsystems:
                    status = "DEFAULT_CFG"
                    break
        return status

    def update_file_cache(self):
        # find current files
        self.current_files = {}
        dnum = 0
        sense_num = 0
        for root, dirs, fns in os.walk(self.BASE_DIRECTORY):
            for d in dirs:
                if d.startswith("D"):
                    try:
                        num = int(d[1:])
                        if num > dnum:
                            dnum = num
                    except:
                        pass

            for fn in fns:
                pth = os.path.join(root, fn)
                file_stats = os.stat(pth)
                self.current_files[fn] = file_stats.st_size
                if fn.startswith("SENS"):
                    try:
                        li = fn.split(".")[0].split("_")
                        num = int(li[2])
                        di = int(li[1])
                        if di > dnum:
                            dnum = di
                        if num > sense_num:
                            sense_num = num
                        self.last_dir_num = dnum
                        self.last_sens_num = sense_num
                    except:
                        pass
        print(self.last_dir_num)
        print(self.last_sens_num)

    def nuke_state_function(self):
        self.nuke_acsense()
        for i in range(30):
            self.watchdog_poke()
            sleep(1)
        self.state = "WAIT"

    def init_state_function(self):
        self.move_folders()
        # we DON'T do this anymore, DDH pulls them
        # self.start_lowell_transfer()
        self.state = "DISCONNECTED"

    def disconnected_state_function(self):
        status = self.detect_acsense_mode()
        if status == "DISCONNECTED" or status == "UNKNOWN":
            sleep(self.DISCONNECTED_POLL_TIME)
            return
        elif status == "DEFAULT":
            self.state = "DEFAULT"
        elif status == "DEFAULT_CONFIG":
            self.state = "DEFAULT"  # still want to reset out of this
        elif status == "OFFLOAD":
            self.state = "OFFLOAD"  # should we reset here since we are coming out of disconnected state?
        elif status == "OFFLOAD_CFG":
            self.state = "DEFAULT"  # shouldn't be here. Need to reset

    def default_state_function(self):
        # reset the unit to get into offload state
        self.serial.reset_input_buffer()
        self.reset_acsense()
        self.state = "RESETTING"

    def resetting_state_function(self):
        reset_detected = False
        for i in range(max(int(10 / self.SERIAL_TIMEOUT), 10)):
            line = self.serial.readline().decode(errors="ignore")
            print(line)
            if line.strip() == "Press 1 to enter data offload mode":
                print("reset detected")
                sleep(1)
                reset_detected = True
                self.serial.write("1".encode())
                break
        if not reset_detected:
            sleep(10)
            self.state = "DISCONNECTED"
            return
        for i in range(max(int(30 / self.SERIAL_TIMEOUT), 30)):
            status = self.detect_acsense_mode()
            if status == "OFFLOAD":
                self.state = "OFFLOAD"
                return
        self.state = "DISCONNECTED"

    def offloading_state_function(self):
        self.watchdog_poke()
        sleep(1)
        self.watchdog_poke()
        self.xfer_thread_run = True
        xfer_thread = threading.Thread(target=self.transfer_files)
        xfer_thread.start()
        fail_count = 0
        self.last_timeout_stat = datetime.datetime.now()
        self.active_file_name = "Establishing Connection"
        while True:
            self.watchdog_poke()
            sleep(1)
            if self.status_label is not None:
                self.status_label.config(text=self.state)
                self.file_label.config(text=self.active_file_name)

            status = self.detect_acsense_mode()
            if not status == "OFFLOAD":
                # self.xfer_thread_run = False
                fail_count += 1
            else:
                fail_count = 0
            if fail_count > 3:
                self.xfer_thread_run = False
                self.state = "DISCONNECTED"
                break
            if datetime.datetime.now() - self.last_timeout_stat > datetime.timedelta(seconds=60):
                print("Transfer timeout")
                self.xfer_thread_run = False
                self.state = "DEFAULT"
                break
            if not xfer_thread.is_alive():
                if self.xfer_success:
                    self.state = "NUKE"
                else:
                    self.state = "DISCONNECTED"
                break

    def wait_state_function(self):
        fail_count = 0
        for i in range(5):
            self.watchdog_poke()
            sleep(1)
            status = self.detect_acsense_mode()
            if not status == "OFFLOAD":
                continue
            else:
                return
        self.state = "DISCONNECTED"

    def move_folders(self):
        # move data folder to offload
        archive_path = "/home/acbotics/offload"
        list_dir = os.listdir(self.BASE_DIRECTORY)
        for sub_dir in list_dir:
            dir_to_move = os.path.join(self.BASE_DIRECTORY, sub_dir)
            target = os.path.join(archive_path, sub_dir)
            while os.path.exists(target):
                target += "_"
            shutil.move(dir_to_move, target)

    # behavior:
    # plug sonde in
    # (push button?)
    # reset Sonde via serial
    # force boot into offload mode
    # start sending string to keep unit from watchdog

    def transfer_files(self):
        self.xfer_success = False
        sleep(10)
        if self.current_files is None:
            self.update_file_cache()
        timestamp = datetime.datetime.now()
        target_dir = os.path.join(
            self.BASE_DIRECTORY, timestamp.strftime("%Y%m%d_%H%M%S")
        )
        os.makedirs(target_dir)
        if not self.ftp is None:
            self.ftp.close()
            self.ftp = None
        opened = False
        for i in range(3):
            try:
                self.ftp = FTP("192.168.2.56")
                opened = True
                break
            except:
                sleep(2)
        if opened == False:
            print("Failed to open ftp")
            return
        self.ftp.login()
        self.ftp.cwd("/")
        root_dir = []

        def receive_line(recv):
            dic = {}
            size = recv[25:41]
            dic["fn"] = recv[53:]
            dic["size"] = size
            dic["date"] = recv[41:52]
            root_dir.append(dic)

        ls = self.ftp.retrlines("LIST", receive_line)

        latest_found = False
        for i in range(31):
            if not self.xfer_thread_run:
                try:
                    self.ftp.close()
                except:
                    pass
                return
            data_dir = {}

            def receive_data_line(recv):
                dic = {}
                size = recv[25:41]
                if int(size) == 0:
                    print("skipping 0 size line")
                    return

                fn = recv[53:].strip()
                dic["size"] = int(size)
                dic["date"] = recv[41:52]
                data_dir[fn] = dic

            # iterate backwards over the directories
            dir_name = "D" + str(31 - i)
            self.ftp.cwd("/" + dir_name)
            print(dir_name)
            ls = self.ftp.retrlines("LIST", receive_data_line)
            if len(data_dir.keys()) > 0:
                # determine latest file.
                if "upload.flag" in data_dir.keys():
                    print("Folder already synced: " + dir_name)
                    continue
                data_folder = os.path.join(target_dir, dir_name)
                os.makedirs(data_folder)

                fns = reversed(sorted(data_dir.keys()))
                for fn in fns:
                    print(fn)
                    self.last_timeout_stat = datetime.datetime.now()
                    self.active_file_name = fn
                    if "." in fn:  # .startswith("SENS_"):
                        if latest_found is False:
                            latest_found = True
                        if fn in self.current_files.keys():
                            size = self.current_files[fn]
                            if data_dir[fn]["size"] == 0:
                                print("Skipping 0 sized file: " + fn)
                                continue
                            if size == data_dir[fn]["size"]:
                                print("skipping %s as we already have it" % (fn,))
                                continue
                            else:
                                print(
                                    "size mismatch on %s. %d!=%d Redownloading"
                                    % (fn, size, data_dir[fn]["size"])
                                )
                        # get the file
                        outfn = os.path.join(data_folder, fn)
                        with open(outfn, "wb") as fp:
                            self.ftp.retrbinary("RETR %s" % (fn,), fp.write)
                            print("retrieved: " + repr(fn))
                print("Directory Complete. Uploading breadcrumb")
                ff = BytesIO(b"Done\r\n")
                self.ftp.storlines("STOR upload.flag", ff)

        self.update_file_cache()
        self.ftp.close()
        self.xfer_success = True
        self.move_folders()

        # self.start_lowell_transfer()
        # we DON'T DO this anymore, DDH will pull them
        print("FTP Done")

    def on_closing_window(self):
        self.gui.destroy()
        sys.exit()

    def run_gui(self):
        self.gui = tkinter.Tk()
        sonde_name_label = tkinter.Label(self.gui, text="Sonde Transfer Status", font=("Courier", 18))
        sonde_name_label.pack()
        self.status_label = tkinter.Label(self.gui, text="Init", font=("Courier", 48))
        self.status_label.pack()
        self.file_label = tkinter.Label(self.gui, text="", font=("Courier", 18))
        self.file_label.pack()
        separator = tkinter.ttk.Separator(self.gui, orient='horizontal')
        separator.pack()
        lowell_name_label = tkinter.Label(self.gui, text="Lowell Transfer Status", font=("Courier", 18))
        lowell_name_label.pack()
        self.lowell_status_label = tkinter.Label(self.gui, text="ready", font=("Courier", 48))
        self.lowell_status_label.pack()
        self.lowell_substatus_label = tkinter.Label(self.gui, text="", font=("Courier", 18))
        self.lowell_substatus_label.pack()
        self.gui.protocol("WM_DELETE_WINDOW", self.on_closing_window)

        thread = threading.Thread(target=sm.run)

        thread.start()
        self.gui.attributes("-fullscreen", True)
        self.gui.mainloop()


if __name__ == "__main__":
    sm = StateMachine()
    sm.run_gui()
