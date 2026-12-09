-- 文件索引全文加速：名称/父目录/拼音的二元组倒排，支持 2 个汉字即时搜索。
CREATE VIRTUAL TABLE IF NOT EXISTS file_index_fts USING fts5(
    name_grams,
    parent_grams,
    pinyin_grams,
    initials_grams,
    tokenize='unicode61',
    detail=none,
    content='',
    contentless_delete=1
);
