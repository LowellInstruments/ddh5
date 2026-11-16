import datetime
import os
from utils.ddh_common import ddh_get_path_to_folder_dl_files



SL_CELL_DATA_PATH_OUT_TEMPLATE = '{}/sl_cell_data_{}.log'



# you can easily sum all the AWS-cp sizes like this
# $ cat <logfile> | cut -d ',' -f 3 | awk '{sum += $1} END {print sum}'



def _get_path_to_log_cell_data():
    return SL_CELL_DATA_PATH_OUT_TEMPLATE.format(
        ddh_get_path_to_folder_dl_files(),
        str(datetime.datetime.now().strftime('%Y%m'))
    )



def _add_operation_to_cell_data_log(p, op):
    assert op in ['UPLOAD', 'DOWNLOAD']
    bn = os.path.basename(p)
    z = os.path.getsize(p)
    with open(_get_path_to_log_cell_data(), 'a') as f_out_sl:
        f_out_sl.write(f'{op},{bn},{z}\n')




def add_upload_to_cell_data_log(p_upload):
    _add_operation_to_cell_data_log(p_upload, 'UPLOAD')



def add_download_to_cell_data_log(p_download):
    _add_operation_to_cell_data_log(p_download, 'DOWNLOAD')



