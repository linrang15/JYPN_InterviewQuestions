"""界面层：只依赖 models 与 douban，不出现 URL 与解析规则。

模块职责：
    worker        后台取数（QThread），避免网络请求阻塞 UI
    disclaimer    第三方购票免责声明确认
    movie_grid    海报网格、自定义 delegate、缩略图列表、异步图片加载
    detail_panel  影片详情面板
    main_window   主窗口：三栏数据视图 + 详情面板 + 城市切换 + 搜索
"""
