{
    "GlobalVar": [
        {
            "vardef": "True",
            "vardefPwdShow": "",
            "vardesc": "继续标识",
            "varname": "go_on_flag",
            "vartag": "2026111309555018367",
            "vartype": "EIT_ProVar_Var"
        },
        {
            "vardef": "r\"D:\\RPA\\Project\\net_down-1.0.0.4\\conf\\Net_Down_config.ini\"",
            "vardefPwdShow": "",
            "vardesc": "配置文件路径",
            "varname": "config_path",
            "vartag": "20261113102624105119",
            "vartype": "EIT_ProVar_Var"
        },
        {
            "vardef": "",
            "vardefPwdShow": "",
            "vardesc": "",
            "varname": "file_transfer_result",
            "vartag": "20261113125925695227",
            "vartype": "EIT_ProVar_Var"
        },
        {
            "vardef": "",
            "vardefPwdShow": "",
            "vardesc": "",
            "varname": "err_message",
            "vartag": "20261125133232599934",
            "vartype": "EIT_ProVar_Var"
        },
        {
            "vardef": "True",
            "vardefPwdShow": "",
            "vardesc": "",
            "varname": "stop_mode",
            "vartag": "20261126091833021278",
            "vartype": "EIT_ProVar_Var"
        }
    ],
    "OpenFlow": "[\n    {\n        \"seq\": \"Main\",\n        \"tag\": \"2026031019252139986\",\n        \"title\": \"Main\",\n        \"type\": \"bp\"\n    },\n    {\n        \"seq\": \"initialization\",\n        \"tag\": \"202611191609291291921\",\n        \"title\": \"initialization\",\n        \"type\": \"bp\"\n    },\n    {\n        \"current-tab\": \"true\",\n        \"seq\": \"screen_unlock\",\n        \"tag\": \"20261117154451678460\",\n        \"title\": \"screen_unlock\",\n        \"type\": \"bp\"\n    },\n    {\n        \"seq\": \"download_confi\",\n        \"tag\": \"20261113102519043108\",\n        \"title\": \"download_confi\",\n        \"type\": \"bp\"\n    }\n]\n",
    "ProInfo": {
        "CodeCustomCount": "0",
        "ProAbsolutePath": "D:/RPA/Project/net_down-1.0.0.4",
        "ProChange": "2026/12/14 11:59:45",
        "ProColorRef": "3",
        "ProCreate": "2026/03/10 19:25:21",
        "ProDesc": "SIT 2.10 邮件模板更新",
        "ProDocVersion": "1.0.0.4",
        "ProImports": "",
        "ProIsAdminRun": "0",
        "ProIsNewReturn": "1",
        "ProName": "Net_down",
        "ProStudio": "2025.2.0.163",
        "ProTag": "2026031019252139584",
        "ProTheme": "light",
        "ProUIADeepMatch": "1",
        "ProUserID": "2453E25CF77F2CDF2D7DC63B518E17FE",
        "ProUserName": "EBDEMO",
        "ProVersion": "1.0.0.30",
        "operatingSystem": 0,
        "releaseUserName": "ebshk04"
    },
    "SeqGroupList": [
        {
            "groupname": "others",
            "grouptag": "20261112152528655772"
        },
        {
            "groupname": "backup",
            "grouptag": "20261112150727862690"
        },
        {
            "groupname": "Initialization",
            "grouptag": "20261113102501592107"
        },
        {
            "groupname": "Get_email_save_file",
            "grouptag": "20261112161019817785"
        },
        {
            "groupname": "Import_file_export_report",
            "grouptag": "20261112161758707797"
        },
        {
            "groupname": "Process_excel",
            "grouptag": "20261113123618144224"
        },
        {
            "groupname": "Process_Marex",
            "grouptag": "20261113134247361324"
        }
    ],
    "SeqPythonModuleList": [
        {
            "grouptag": "20261112161019817785",
            "name": "email_receiver",
            "tag": "20261112141836995684"
        },
        {
            "grouptag": "20261113123618144224",
            "name": "ma_excel_processor",
            "tag": "20261113133403650286"
        },
        {
            "grouptag": "20261113134247361324",
            "name": "excel_close_unsaved",
            "tag": "2026111910150222351"
        },
        {
            "grouptag": "20261112152528655772",
            "name": "email_sender",
            "tag": "20261112153413011775"
        },
        {
            "grouptag": "20261112161758707797",
            "name": "file_transfer",
            "tag": "20261112165740725812"
        },
        {
            "grouptag": "20261113102501592107",
            "name": "file_cleaner",
            "tag": "20261113132313022266"
        },
        {
            "grouptag": "20261113134247361324",
            "name": "excel_open_maximize",
            "tag": "20261119120432316908"
        },
        {
            "grouptag": "20261112152528655772",
            "name": "input_simulator",
            "tag": "20261112173905535906"
        },
        {
            "grouptag": "20261113102501592107",
            "name": "outlook_guard",
            "tag": "20261117140738369189"
        },
        {
            "grouptag": "20261112161758707797",
            "name": "accdb_opener",
            "tag": "20261125104107702605"
        },
        {
            "grouptag": "20261112152528655772",
            "name": "floating_toast",
            "tag": "20261119114143460735"
        },
        {
            "grouptag": "20261113102501592107",
            "name": "config_reader",
            "tag": "20261119105040558196"
        },
        {
            "grouptag": "20261113134247361324",
            "name": "outlook_draft_saver",
            "tag": "202611251423249661115"
        },
        {
            "grouptag": "20261113102501592107",
            "name": "net_down_file_checker",
            "tag": "202611191513436541443"
        },
        {
            "grouptag": "20261113102501592107",
            "name": "timed_msgbox",
            "tag": "2026112414414977746"
        }
    ],
    "SeqTextFileList": [
    ],
    "SequenceList": [
        {
            "sdc": "",
            "seq": "retry_module",
            "seqptag": "20261112150727862690",
            "seqret": "1",
            "seqtag": "20261112150842087726",
            "spr": [
            ],
            "spv": [
            ]
        },
        {
            "sdc": "处理MA文件",
            "seq": "process_MA",
            "seqptag": "20261113123618144224",
            "seqret": "1",
            "seqtag": "20261113125638439225",
            "spr": [
            ],
            "spv": [
                {
                    "vardef": "",
                    "vardefPwdShow": "",
                    "vardesc": "",
                    "varname": "moved_file_list",
                    "vartag": "20261113130012879231",
                    "vartype": "EIT_ProVar_Var"
                },
                {
                    "vardef": "",
                    "vardefPwdShow": "",
                    "vardesc": "",
                    "varname": "ma_file_path",
                    "vartag": "20261113133447952289",
                    "vartype": "EIT_ProVar_Var"
                }
            ]
        },
        {
            "sdc": "获取每日邮件、储存、记录日志",
            "seq": "get_email_save_file",
            "seqptag": "20261112161019817785",
            "seqret": "1",
            "seqtag": "20261112161302434786",
            "spr": [
            ],
            "spv": [
            ]
        },
        {
            "sdc": "",
            "seq": "Main",
            "seqptag": "",
            "seqret": "1",
            "seqtag": "2026031019252139986",
            "spr": [
            ],
            "spv": [
                {
                    "vardef": "",
                    "vardefPwdShow": "",
                    "vardesc": "",
                    "varname": "lv_mail_path",
                    "vartag": "20260313152442107126",
                    "vartype": "EIT_ProVar_Var"
                },
                {
                    "vardef": "",
                    "vardefPwdShow": "",
                    "vardesc": "",
                    "varname": "lv_file1_path",
                    "vartag": "20260313152630598127",
                    "vartype": "EIT_ProVar_Var"
                },
                {
                    "vardef": "",
                    "vardefPwdShow": "",
                    "vardesc": "",
                    "varname": "lv_file2_path",
                    "vartag": "20260313152645731128",
                    "vartype": "EIT_ProVar_Var"
                },
                {
                    "vardef": "",
                    "vardefPwdShow": "",
                    "vardesc": "",
                    "varname": "lv_bak_path",
                    "vartag": "20260313153058196149",
                    "vartype": "EIT_ProVar_Var"
                },
                {
                    "vardef": "\"\"",
                    "vardefPwdShow": "",
                    "vardesc": "",
                    "varname": "lv_file1_name",
                    "vartag": "20260313153918014150",
                    "vartype": "EIT_ProVar_Var"
                },
                {
                    "vardef": "\"\"",
                    "vardefPwdShow": "",
                    "vardesc": "",
                    "varname": "lv_file2_name",
                    "vartag": "20260313153926655151",
                    "vartype": "EIT_ProVar_Var"
                },
                {
                    "vardef": "r'D:\\temp\\rpa1\\Net Down Report\\Reports'",
                    "vardefPwdShow": "",
                    "vardesc": "",
                    "varname": "lv_reports_path",
                    "vartag": "20260317104200721186",
                    "vartype": "EIT_ProVar_Var"
                },
                {
                    "vardef": "[]",
                    "vardefPwdShow": "",
                    "vardesc": "",
                    "varname": "lv_report_list",
                    "vartag": "20260317104520051187",
                    "vartype": "EIT_ProVar_Var"
                },
                {
                    "vardef": "",
                    "vardefPwdShow": "",
                    "vardesc": "",
                    "varname": "lv_mail_path_list",
                    "vartag": "20260317111116627263",
                    "vartype": "EIT_ProVar_Var"
                },
                {
                    "vardef": "",
                    "vardefPwdShow": "",
                    "vardesc": "",
                    "varname": "ma_file_path",
                    "vartag": "20261126133258522861",
                    "vartype": "EIT_ProVar_Var"
                }
            ]
        },
        {
            "sdc": "",
            "seq": "history_demo",
            "seqptag": "20261112150727862690",
            "seqret": "1",
            "seqtag": "20261112150750591691",
            "spr": [
            ],
            "spv": [
                {
                    "vardef": "",
                    "vardefPwdShow": "",
                    "vardesc": "",
                    "varname": "lv_mail_path",
                    "vartag": "20261112150820815697",
                    "vartype": "EIT_ProVar_Var"
                },
                {
                    "vardef": "",
                    "vardefPwdShow": "",
                    "vardesc": "",
                    "varname": "lv_mail_path_list",
                    "vartag": "20261112150820843698",
                    "vartype": "EIT_ProVar_Var"
                },
                {
                    "vardef": "[]",
                    "vardefPwdShow": "",
                    "vardesc": "",
                    "varname": "lv_report_list",
                    "vartag": "20261112150820869699",
                    "vartype": "EIT_ProVar_Var"
                }
            ]
        },
        {
            "sdc": "将interface文件夹的文件移动至Net_Down_Report的同级目录",
            "seq": "file_move",
            "seqptag": "20261112161758707797",
            "seqret": "1",
            "seqtag": "20261112163425116798",
            "spr": [
            ],
            "spv": [
            ]
        },
        {
            "sdc": "",
            "seq": "sendmail",
            "seqptag": "20261112150727862690",
            "seqret": "1",
            "seqtag": "20260317112400296267",
            "spr": [
            ],
            "spv": [
            ]
        },
        {
            "sdc": "",
            "seq": "process_Marex",
            "seqptag": "20261113134247361324",
            "seqret": "1",
            "seqtag": "20261113134309074325",
            "spr": [
            ],
            "spv": [
            ]
        },
        {
            "sdc": "开启Access\nImport和Export",
            "seq": "import_export",
            "seqptag": "20261112161758707797",
            "seqret": "1",
            "seqtag": "20261112172044599815",
            "spr": [
            ],
            "spv": [
                {
                    "vardef": "",
                    "vardefPwdShow": "",
                    "vardesc": "点击import后获取的弹窗文本",
                    "varname": "import_info",
                    "vartag": "20261112172845390901",
                    "vartype": "EIT_ProVar_Var"
                },
                {
                    "vardef": "",
                    "vardefPwdShow": "",
                    "vardesc": "继续标识",
                    "varname": "go_on_flag1",
                    "vartag": "20261112174811790914",
                    "vartype": "EIT_ProVar_Var"
                },
                {
                    "vardef": "",
                    "vardefPwdShow": "",
                    "vardesc": "",
                    "varname": "err_detail",
                    "vartag": "20261125102807400598",
                    "vartype": "EIT_ProVar_Var"
                }
            ]
        },
        {
            "sdc": "运行错误时发送错误报告到指定邮箱(默认只创建草稿，不发送)",
            "seq": "alarm_email",
            "seqptag": "20261112152528655772",
            "seqret": "1",
            "seqtag": "20261112152534968773",
            "spr": [
                {
                    "inpar_required": "false",
                    "varReturnPinID": "1",
                    "vardef": "\"\"",
                    "vardefPwdShow": "",
                    "vardesc": "报错时截图输出目录",
                    "vardirection": "output",
                    "varname": "error_capture",
                    "varsprtype": "any",
                    "vartag": "2026111310013255389",
                    "vartype": ""
                },
                {
                    "inpar_required": "false",
                    "varReturnPinID": "",
                    "vardef": "",
                    "vardefPwdShow": "",
                    "vardesc": "错误报告的正文邮件",
                    "vardirection": "input",
                    "varname": "html_content",
                    "varsprtype": "any",
                    "vartag": "20261113100324151103",
                    "vartype": ""
                }
            ],
            "spv": [
                {
                    "vardef": "",
                    "vardefPwdShow": "",
                    "vardesc": "配置文件路径",
                    "varname": "lv_config_path",
                    "vartag": "20261113103404024171",
                    "vartype": "EIT_ProVar_Var"
                }
            ]
        },
        {
            "sdc": "",
            "seq": "process",
            "seqptag": "20261112150727862690",
            "seqret": "1",
            "seqtag": "20260317115008062385",
            "spr": [
                {
                    "inpar_required": "false",
                    "varReturnPinID": "",
                    "vardef": "r\"D:\\Dayend_Workspace\\MA_202603171131.xls\"",
                    "vardefPwdShow": "",
                    "vardesc": "",
                    "vardirection": "input",
                    "varname": "pv_ma_path",
                    "varsprtype": "any",
                    "vartag": "20260317115053055389",
                    "vartype": ""
                }
            ],
            "spv": [
            ]
        },
        {
            "sdc": "关闭Access",
            "seq": "close_Access",
            "seqptag": "20261112161758707797",
            "seqret": "1",
            "seqtag": "20261113104611602207",
            "spr": [
            ],
            "spv": [
            ]
        },
        {
            "sdc": "错误截图报告",
            "seq": "error_report",
            "seqptag": "20261112152528655772",
            "seqret": "1",
            "seqtag": "2026111309512033547",
            "spr": [
                {
                    "inpar_required": "false",
                    "varReturnPinID": "1",
                    "vardef": "\"\"",
                    "vardefPwdShow": "",
                    "vardesc": "报错时截图输出目录",
                    "vardirection": "output",
                    "varname": "error_capture",
                    "varsprtype": "str",
                    "vartag": "20261101234558676696",
                    "vartype": ""
                }
            ],
            "spv": [
            ]
        },
        {
            "sdc": "获取配置文件参数后赋值",
            "seq": "get_param",
            "seqptag": "20261112150727862690",
            "seqret": "1",
            "seqtag": "20261119110900435231",
            "spr": [
            ],
            "spv": [
                {
                    "vardef": "",
                    "vardefPwdShow": "",
                    "vardesc": "",
                    "varname": "lv_1",
                    "vartag": "20261119110923312234",
                    "vartype": "EIT_ProVar_Var"
                }
            ]
        },
        {
            "sdc": "",
            "seq": "initialization",
            "seqptag": "20261113102501592107",
            "seqret": "1",
            "seqtag": "202611191609291291921",
            "spr": [
            ],
            "spv": [
                {
                    "vardef": "",
                    "vardefPwdShow": "",
                    "vardesc": "继续标识(局部)",
                    "varname": "lv_go_on_flag",
                    "vartag": "20261125132857248878",
                    "vartype": "EIT_ProVar_Var"
                }
            ]
        },
        {
            "sdc": "",
            "seq": "update_confi",
            "seqptag": "20261112152528655772",
            "seqret": "1",
            "seqtag": "20261119114942069902",
            "spr": [
            ],
            "spv": [
            ]
        },
        {
            "sdc": "检测当日邮件附件是否已存在，如果存在就停止运行\n",
            "seq": "file_check",
            "seqptag": "20261113102501592107",
            "seqret": "1",
            "seqtag": "202611191514091731444",
            "spr": [
            ],
            "spv": [
            ]
        },
        {
            "sdc": "运行错误时发送错误报告到指定邮箱(默认只创建草稿，不发送)",
            "seq": "success_email",
            "seqptag": "20261112152528655772",
            "seqret": "1",
            "seqtag": "202611260904318821818",
            "spr": [
                {
                    "inpar_required": "false",
                    "varReturnPinID": "1",
                    "vardef": "\"\"",
                    "vardefPwdShow": "",
                    "vardesc": "报错时截图输出目录",
                    "vardirection": "output",
                    "varname": "error_capture",
                    "varsprtype": "any",
                    "vartag": "202611260904319011819",
                    "vartype": ""
                },
                {
                    "inpar_required": "false",
                    "varReturnPinID": "",
                    "vardef": "\"\"\"\n<p>RPA任务完成</p>\n<br>\n<p>RPA Robot</p>\n\"\"\"",
                    "vardefPwdShow": "",
                    "vardesc": "错误报告的正文邮件",
                    "vardirection": "input",
                    "varname": "html_content",
                    "varsprtype": "any",
                    "vartag": "202611260904319161820",
                    "vartype": ""
                }
            ],
            "spv": [
                {
                    "vardef": "",
                    "vardefPwdShow": "",
                    "vardesc": "配置文件路径",
                    "varname": "lv_config_path",
                    "vartag": "202611260904319331821",
                    "vartype": "EIT_ProVar_Var"
                }
            ]
        },
        {
            "sdc": "下载配置文件",
            "seq": "download_confi",
            "seqptag": "20261113102501592107",
            "seqret": "1",
            "seqtag": "20261113102519043108",
            "spr": [
            ],
            "spv": [
            ]
        },
        {
            "sdc": "",
            "seq": "test_mode",
            "seqptag": "20261112152528655772",
            "seqret": "1",
            "seqtag": "20261126091854822279",
            "spr": [
            ],
            "spv": [
            ]
        },
        {
            "sdc": "",
            "seq": "file_clean",
            "seqptag": "20261113102501592107",
            "seqret": "1",
            "seqtag": "20261113132359134267",
            "spr": [
            ],
            "spv": [
            ]
        },
        {
            "sdc": "启动outlook",
            "seq": "start_outlook",
            "seqptag": "20261113102501592107",
            "seqret": "1",
            "seqtag": "20261117133018799186",
            "spr": [
            ],
            "spv": [
            ]
        },
        {
            "sdc": "",
            "seq": "screen_unlock",
            "seqptag": "20261113102501592107",
            "seqret": "1",
            "seqtag": "20261117154451678460",
            "spr": [
            ],
            "spv": [
            ]
        }
    ]
}
