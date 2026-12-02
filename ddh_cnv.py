import glob
import os
import time
import redis
from ddh.acsense_utils.acsense_gps import get_start_unix_time_from_gps_file
from ddh.acsense_utils._parser.parser import Parser
from ddh.acsense_utils.parser_gui import Parser_GUI_Tk
from ddh.graph_draw import graph_request
from lix.lix import parse_lid_v2_data_file
from mat.data_converter import (
    default_parameters,
    DataConverter
)
from mat.data_file_factory import load_data_file
from mat.lix import (
    id_lid_file_flavor,
    LID_FILE_V1, LID_FILE_V2,
    lid_file_v2_has_sensor_data_type
)
from utils.redis import (
    RD_DDH_CNV_QUEUE,
    RD_DDH_GUI_PLOT_REASON,
    RD_DDH_GUI_PLOT_FOLDER,
    RD_DDH_GUI_NO_EXPIRES_PERIODIC_REFRESH_HISTORY_TABLE,
    RD_DDH_GUI_NO_EXPIRES_PERIODIC_REFRESH_SONDES_DROPDOWNS
)
from utils.ddh_common import (
    TESTMODE_FILENAME_PREFIX,
    ddh_get_path_to_folder_dl_files,
    ddh_get_path_to_root_application_folder,
    ddh_get_path_to_db_new_history_file,
    ddh_calc_stats_of_csv_file_for_history_table,
    ddh_get_path_local_folder_dl_files_sondes
)
from ddh_log import lg_cnv as lg



# =========================================================
# ddh_cnv
#   - dequeues requests to convert LID to CSV from BLE
#   - creates CSV symlinks for  AWS copy queue
#   - also enqueues new requests to plot
# =========================================================



r = redis.Redis('localhost', port=6379)
PERIOD_CNV_SECS = 3600 * 12
BAROMETRIC_PRESSURE_SEA_LEVEL_IN_DECIBAR = 10.1
DDH_BPSL = BAROMETRIC_PRESSURE_SEA_LEVEL_IN_DECIBAR
PATH_FOL_DL_SONDES = ddh_get_path_local_folder_dl_files_sondes()
PATH_FOL_UPLOAD = str(ddh_get_path_to_root_application_folder()) + '/upload'
os.makedirs(PATH_FOL_UPLOAD, exist_ok=True)
g_ls_sondes_dat_files_cnv_error = []



def _lid_v1_file_has_sensor_data_type(path, suffix):
    if suffix in ('_TDO', '_CTD', '_pH'):
        # this cannot be
        return None
    _map = {
        "_DissolvedOxygen": "DOS",
        "_Temperature": "TMP",
        "_Pressure": "PRS"}
    header = load_data_file(path).header()
    return header.tag(_map[suffix])



def _convert_lid_file_v1(f, suf):
    if id_lid_file_flavor(f) != LID_FILE_V1:
        return 1
    bn = os.path.basename(f)
    dn = os.path.dirname(f).split('/')[-1]
    lg.a(f"converting LID file v1 {dn}/{bn} for suffix {suf}")

    # check v1 file header to skip files w/o this sensor data / suffix
    if not _lid_v1_file_has_sensor_data_type(f, suf):
        lg.a(f'warning, skip v1 conversion, file {dn}/{bn} has no {suf} data')
        return 1

    # old v1 conversion
    _params = default_parameters()
    DataConverter(f, _params).convert()
    lg.a(f"OK, converted LID file v1 {dn}/{bn} for suffix {suf}")
    return 0



def _convert_lid_file_v2(f, suf):
    if id_lid_file_flavor(f) != LID_FILE_V2:
        return 1
    if not lid_file_v2_has_sensor_data_type(f, suf):
        return 1
    bn = os.path.basename(f)
    dn = os.path.dirname(f).split('/')[-1]
    lg.a(f"converting LID file v2 {dn}/{bn} suffix {suf}")
    rv = parse_lid_v2_data_file(f, create_csf=True)
    lg.a(f"OK, converted LID file v2 {dn}/{bn} suffix {suf}")
    return rv




def _convert_lid_file(p):

    for suf in ("_DissolvedOxygen", "_Temperature", "_Pressure", "_TDO", "_CTD", "_pH"):
        if os.path.basename(p).startswith('test'):
            return 1, ''
        if TESTMODE_FILENAME_PREFIX in os.path.basename(p):
            return 1, ''
        if not p.endswith('.lid'):
            bn = os.path.basename(p)
            lg.a(f'error, filename {bn} does not end in .lid')
            return 1, ''


        # SKIP when CSV files already exist
        f_csv = f"{p.split('.')[0]}{suf}.csv"
        if os.path.exists(f_csv):
            bn = os.path.basename(p)
            lg.a(f'CSV file already exists for {bn}')
            return 1, ''


        # try to convert LID file
        try:
            rv_v1 = _convert_lid_file_v1(p, suf)
            rv_v2 = _convert_lid_file_v2(p, suf)
            if rv_v1 == 0 or rv_v2 == 0:
                graph_request(reason='ble')

                # ----------------------------------------------------------
                # SYM: create a symlink for AWS to know to upload CSV file
                # ----------------------------------------------------------
                fol = str(ddh_get_path_to_root_application_folder())
                os.makedirs(f'{fol}/upload', exist_ok=True)
                f_csv = p.replace('.lid', f'{suf}.csv')
                link_csv = f'{fol}/upload/{os.path.basename(f_csv)}'
                if not os.path.exists(link_csv):
                    os.symlink(f_csv, link_csv)
                return 0, f_csv

        except (ValueError, Exception) as ex:
            bn = os.path.basename(p)
            lg.a(f"error, converting file {bn}, metric {suf} --> {str(ex)}")
            return 1, ''



def _boot_cnv():

    # upon boot, enqueue LID files w/o CSV to our OWN CNV queue
    fol = ddh_get_path_to_folder_dl_files()
    mask_all_lid = f'{fol}/**/*.lid'
    ls_lid = glob.glob(mask_all_lid, recursive=True)
    for pb in ls_lid:
        pc = pb.replace('.lid', '')
        mask_one_csv = f'{pc}*.csv'
        ls_csv = glob.glob(mask_one_csv, recursive=True)
        if not ls_csv:
            bn = os.path.basename(pb)
            lg.a(f'boot, push {bn} to own queue')
            r.rpush(RD_DDH_CNV_QUEUE, pb)





def _ddh_cnv():

    r.delete(RD_DDH_CNV_QUEUE)
    _boot_cnv()


    while 1:

        # prevent CPU hog
        time.sleep(2)


        # dequeue messages that may contain '&SN' or not
        ls_converted_files = []
        q = RD_DDH_CNV_QUEUE
        for i in range(r.llen(q)):
            _, p = r.blpop([q])
            p = p.decode()
            sn = ''
            dt_s = ''
            e = ''
            rr = ''
            if '&' in p:
                # SN filled at BLE download
                p, sn, dt_s, e, rr = p.split('&')
                lg.a(f'dequeuing file {bn} upon BLE download')
            else:
                # SN empty at CNV / DDH booting
                lg.a(f'dequeuing file {bn} upon DDH booting')


            # --------------------------------
            # convert LID file from queue
            # no super-sonde files here
            # --------------------------------

            rv, path_csv = _convert_lid_file(p)
            if rv == 0:
                ls_converted_files.append(p)
                if sn and 'ok' in e.lower():
                    # conversion request from BLE, add it to history table
                    try:
                        lg.a(f'summarizing file {os.path.basename(path_csv)} for history table')
                        summary = ddh_calc_stats_of_csv_file_for_history_table(path_csv)

                        # BLE download as OK to history
                        # search for 'download BLE ERR to history'
                        path_file_history = ddh_get_path_to_db_new_history_file()
                        with open(path_file_history, 'a') as f:
                            f.write(f'{sn.lower()},{dt_s},{e},{rr},{summary}\n')
                    except Exception as ex:
                        lg.a(f'error, csv_do_summary -> {ex}')
                    finally:
                        r.set(RD_DDH_GUI_NO_EXPIRES_PERIODIC_REFRESH_HISTORY_TABLE, 1)

            else:
                lg.a(f'error, converting file {bn}')


        # send logger CSV files to be plotted
        for pb in ls_converted_files:
            mask = pb.replace('.lid', '') + '*.csv'
            ls_csv = glob.glob(mask)
            for pc in ls_csv:
                bn = os.path.basename(str(pc))
                dn = os.path.dirname(str(pc))
                lg.a(f'post conversion plot = {bn}')
                r.set(RD_DDH_GUI_PLOT_REASON, 'BLE')
                r.set(RD_DDH_GUI_PLOT_FOLDER, dn)



        # ----------------------------------------------------
        # PERIODICALLY convert DAT files for acbotics sondes
        # ----------------------------------------------------

        ls_sens_dat_files = glob.glob(f'{PATH_FOL_DL_SONDES}/**/*SENS*.dat', recursive=True)
        cnv_dat = False
        for pld in ls_sens_dat_files:

            # ignore bad ones we know
            if pld in g_ls_sondes_dat_files_cnv_error:
                continue


            bn = os.path.basename(pld).replace('.dat', '')
            # bn: SENS_32_25.dat
            ls_csv_files = glob.glob(f'{PATH_FOL_DL_SONDES}/**/{bn}*.csv', recursive=True)
            if ls_csv_files:
                # PROBABLY already converted
                continue

            # otherwise, convert SENS.dat file
            pr = Parser()
            # use_int = True
            # rv = pr.parse_ac_file(fn_dat, use_int=use_int, export=True, output_dir=fol_dst)
            try:
                parsed = {pld: pr.parse_sense_file(pld)}
                Parser_GUI_Tk.save_csv_callback(parsed, output_dir=PATH_FOL_DL_SONDES)
                cnv_dat = True
            except (Exception, ) as ex:
                lg.a(f'error, converting {pld} -> {ex}')
                cnv_dat = False
                g_ls_sondes_dat_files_cnv_error.append(pld)


            # read ACBOTICS GPS file
            p_gps = pld.replace('.dat', '_gps.csv')
            if not os.path.exists(p_gps):
                lg.a(f'error, conversion of {bn} generated no Acbotics GPS file')
                continue
            start_time = get_start_unix_time_from_gps_file(p_gps)
            if start_time == 0:
                lg.a(f'error, GPS conversion of {bn} generated no good start_time')
                continue

            # write LOWELL GPS file w/ base timestamp that we use to plot
            p_gps_li = p_gps.replace('_gps.csv', '_gps_li.csv')
            with open(p_gps_li, 'w') as f:
                f.write(str(start_time))


            # -----------------------------------------------------------------
            # write symlink SENS_files.dat so AWS can upload-copy-delete them
            # -----------------------------------------------------------------

            bn_pld = os.path.basename(pld)
            link = f'{PATH_FOL_UPLOAD}/{bn_pld}'
            if not os.path.exists(link):
                lg.a(f'note, creating SENS.dat upload symlink to {bn_pld}')
                if os.path.islink(link):
                    os.unlink(link)
                os.symlink(pld, link)


        # update GUI sondes plot dropdowns if something got converted
        if cnv_dat:
            r.set(RD_DDH_GUI_NO_EXPIRES_PERIODIC_REFRESH_SONDES_DROPDOWNS, value=1)


        # ---------------------------------------------------------------
        # symlink AC_files.dat is done in WSS to prevent race condition
        # ---------------------------------------------------------------
        continue




def main_ddh_cnv():
    while 1:
        try:
            _ddh_cnv()
        except (Exception, ) as ex:
            lg.a(f"error, thread CNV restarting after crash -> {ex}")




if __name__ == '__main__':

    # normal run
    main_ddh_cnv()

    # LIX test
    # _convert_lid_file('/home/kaz/PycharmProjects/ddh/dl_files/f0-5e-cd-25-a0-3d/2699991_BIL_20260903_163804.lid')

    # acbotics test
    # pr = Parser()
    # pld = '/home/kaz/PycharmProjects/ddh/dl_files_sondes/20251205_095628/D9/sonde3_SENS_9_1.dat'
    # parsed = {pld: pr.parse_sense_file(pld)}
    # Parser_GUI_Tk.save_csv_callback(parsed, output_dir=PATH_FOL_DL_SONDES)

