import os
import time
import sys
import redis
import setproctitle
from ddh.wss import WSS, RD_ACB_SS_GUI_STATE
from ddh_log import lg_wss as lg
from utils.ddh_common import (
    ddh_this_process_needs_to_quit,
    NAME_EXE_WSS,
    ddh_config_get_dict_of_monitored_sondes,
    ddh_get_path_local_folder_dl_files_sondes,
    app_state_set, EV_BLE_DL_PROGRESS,
    t_str, STR_EV_BLE_DL_PROGRESS,
    ddh_not_enough_space_to_run_super_sonde, EV_BLE_SCAN, STR_EV_BLE_SCAN
)
from utils.redis import RD_DDH_GUI_STATE_EVENT_ICON_LOCK




# =====================================================
# ddh_wss
# downloads wireless super sondes and deletes files
# =====================================================



r = redis.Redis('localhost', port=6379)
p_name = NAME_EXE_WSS
g_d_sondes = ddh_config_get_dict_of_monitored_sondes()




def _ddh_wss(ignore_gui):

    setproctitle.setproctitle(p_name)
    print(f"WSS: process '{p_name}' is running")


    # forever loop downloading super sondes
    while 1:

        if ddh_this_process_needs_to_quit(ignore_gui, p_name):
            sys.exit(0)


        # update GUI
        app_state_set(EV_BLE_SCAN, t_str(STR_EV_BLE_SCAN))


        if ddh_not_enough_space_to_run_super_sonde():
            lg.a('error, not enough space to run DDH for super-sondes')
            time.sleep(60)
            continue


        for sn, ip in g_d_sondes.items():


            # download each Wireless Super Sonde in config.toml
            wss = WSS(ip, sn)
            if not wss.wss_cmd_is_sonde_present():
                # lg.a(f'error, {sn} with {ip} not detected')
                continue


            lg.a(f'debug, DETECTED {sn} with {ip}')


            # know how many files


            # iterate files WITHIN THIS sonde
            while 1:

                # prd: path remote dat file
                prd = wss.wss_cmd_get_next_filename_to_be_pulled()
                if not prd:
                    # lg.a(f'debug, {sn} is empty of files')
                    wss.wss_cmd_redis_set(RD_ACB_SS_GUI_STATE, 'ready')
                    break


                how_many_files_left = wss.wss_cmd_get_number_of_files_in_sonde()
                lg.a(f'debug, still {how_many_files_left} files left in sonde')


                # --------------------------------------------------------------------------
                # pull remote data (prd) file: '/home/pi/.../<date>/D2/AC2_39.dat$1839104'
                # --------------------------------------------------------------------------

                lg.a(f'debug, working with sonde {sn}, ip = {ip}')
                fol = ddh_get_path_local_folder_dl_files_sondes()
                sub_fol_deploy = prd.split('/')[-2]
                sub_fol_timestamp = prd.split('/')[-3]
                prd, z_dat = prd.split('$')
                bn_dat = os.path.basename(prd)
                pld = f'{fol}/{sub_fol_timestamp}/{sub_fol_deploy}/{sn}_{bn_dat}'

                # lg.a(f'debug, fol {fol}')
                # lg.a(f'debug, prd {prd}')
                # lg.a(f'debug, sub_fol_deploy {sub_fol_deploy}')
                # lg.a(f'debug, sub_fol_timestamp {sub_fol_timestamp}')
                # lg.a(f'debug, z_dat {z_dat}')
                # lg.a(f'debug, bn_dat {bn_dat}')
                # lg.a(f'debug, pld {pld}')

                lg.a(f'⬅️ {sn} PULL = {prd}')
                if os.path.exists(pld) and os.path.getsize(pld) == z_dat:
                    lg.a(f'✅ pull OK, REMOTE sonde {bn_dat} already exists LOCALLY')
                    wss.wss_cmd_redis_set(RD_ACB_SS_GUI_STATE, 'ok')
                else:
                    app_state_set(EV_BLE_DL_PROGRESS, t_str(STR_EV_BLE_DL_PROGRESS) + f' {sn}')
                    r.set(RD_DDH_GUI_STATE_EVENT_ICON_LOCK, value=1, ex=1)
                    rv = wss.wss_cmd_pull_remote_file_dat(prd, pld, z_dat)
                    if rv:
                        lg.a(f'❌ error, cannot pull REMOTE sonde file {bn_dat}')
                        wss.wss_cmd_redis_set(RD_ACB_SS_GUI_STATE, 'error')
                        break
                    lg.a(f'✅ pull OK for REMOTE sonde file {bn_dat}')
                    wss.wss_cmd_redis_set(RD_ACB_SS_GUI_STATE, 'ok')



                # ------------------------------------------
                # delete remote file .dat from super sonde
                # ------------------------------------------

                lg.a(f'⬅️ {sn} DELETE = {prd}')
                rv = wss.wss_cmd_delete_remote_filename(prd)
                if rv:
                    lg.a(f'❌ error, cannot delete REMOTE sonde file {bn_dat}')
                    break
                lg.a(f'✅ delete OK for REMOTE sonde file {bn_dat}')


            # time between sondes within same WSS loop
            time.sleep(1)

        # don't hag cpu, time between different WSS loops
        time.sleep(10)




def main_ddh_wss(ignore_gui=False):
    while 1:
        try:
            _ddh_wss(ignore_gui)
        except (Exception, ) as ex:
            lg.a(f"error, process '{p_name}' restarting after crash -> {ex}")




if __name__ == '__main__':

    # normal run
    main_ddh_wss(ignore_gui=False)

    # for debug
    # main_ddh_wss(ignore_gui=True)
