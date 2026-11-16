from ddh.sl_cell_data import (
    add_download_to_cell_data_log,
    add_upload_to_cell_data_log
)




def main(p):
    add_download_to_cell_data_log(p)
    add_upload_to_cell_data_log(p)



if __name__ == '__main__':
    main('/home/kaz/PycharmProjects/bix/main_bix.py')
