
import os
import xlrd
import xlwt
from xlutils.copy import copy

def process_old_xls_files_inplace(file_list):
    """
    组件名称: 处理老格式Excel文件(原地修改)
    功能描述: 检查输入的文件列表，筛选以'MA'开头的文件，对符合条件的文件应用筛选功能并标红，直接保存到原文件。
    @param: file_list (list) 名称: 文件路径列表 示例: ["'file1.xls'", "'file2.xls'"]
    @return: processed_files (list) 名称: 处理后的文件路径列表 示例: ["'file1.xls'", "'file2.xls'"]
    """
    if not file_list or not isinstance(file_list, list):
        raise ValueError("输入的文件列表无效，请提供一个包含文件路径的列表。")
    
    processed_files = []
    
    for file_path in file_list:
        if not os.path.isfile(file_path):
            print(f"文件不存在: {file_path}")
            continue
        
        if not file_path.endswith('.xls'):
            print(f"文件格式不支持: {file_path}")
            continue
        
        if not os.path.basename(file_path).startswith('MA'):
            print(f"文件名不符合条件: {file_path}")
            continue
        
        try:
            # 打开Excel文件
            workbook = xlrd.open_workbook(file_path, formatting_info=True)
            writable_workbook = copy(workbook)
            sheet = workbook.sheet_by_index(0)
            writable_sheet = writable_workbook.get_sheet(0)
            
            # 遍历行，筛选"Add_Offset"列不为"0"的数据
            add_offset_col_index = None
            for col_index in range(sheet.ncols):
                if sheet.cell_value(0, col_index) == "Add_Offset":
                    add_offset_col_index = col_index
                    break
            
            if add_offset_col_index is None:
                print(f"未找到'Add_Offset'列: {file_path}")
                continue
            
            for row_index in range(1, sheet.nrows):
                cell_value = sheet.cell_value(row_index, add_offset_col_index)
                if cell_value != 0:  # 筛选条件
                    # 标红处理
                    style = xlwt.easyxf('pattern: pattern solid, fore_colour red;')
                    for col_index in range(sheet.ncols):
                        writable_sheet.write(row_index, col_index, sheet.cell_value(row_index, col_index), style)
            
            # 保存到原文件
            writable_workbook.save(file_path)
            processed_files.append(file_path)
            print(f"文件处理完成: {file_path}")
        
        except Exception as e:
            print(f"处理文件时出错: {file_path}, 错误: {str(e)}")
    
    return processed_files
