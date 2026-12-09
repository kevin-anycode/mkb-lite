from pathlib import Path

from mkb_core.service.scan import scan_documents


def _scan(root: Path):
    return scan_documents((str(root),), max_results=100)


def test_keeps_real_documents_and_skips_office_lock_and_copies(tmp_path: Path) -> None:
    root = tmp_path / "资料"
    root.mkdir()
    (root / "运维记录20240820.docx").write_bytes(b"docx")
    (root / "方案.pdf").write_bytes(b"pdf")
    (root / "笔记.txt").write_text(
        "这是一份普通笔记，记录了三件待办事项。\n第二行。\n", encoding="utf-8"
    )
    # Office 锁文件、副本、下载中文件
    (root / "~$运维记录20240820.docx").write_bytes(b"lock")
    (root / "方案 - 副本.pdf").write_bytes(b"pdf")
    (root / "新人计划 (2).docx").write_bytes(b"docx")
    (root / "报告.pdf.crdownload").write_bytes(b"pdf")

    result = _scan(root)
    kept = {Path(item.path).name for item in result.items}

    assert kept == {"运维记录20240820.docx", "方案.pdf", "笔记.txt"}
    assert result.skipped_files == 3
    assert result.skipped_reasons.get("temporary_file", 0) == 3


def test_skips_cache_and_log_directories(tmp_path: Path) -> None:
    root = tmp_path / "home"
    (root / "Documents").mkdir(parents=True)
    (root / "Documents" / "周报.docx").write_bytes(b"docx")
    for folder in ("Temp", "logs", "Cache", "node_modules", "AppData"):
        (root / "Documents" / folder).mkdir()
        (root / "Documents" / folder / "垃圾.txt").write_text("x" * 200, encoding="utf-8")

    result = _scan(root)

    assert {Path(item.path).name for item in result.items} == {"周报.docx"}
    assert result.skipped_folders == 5
    assert result.skipped_reasons.get("cache_or_system_folder", 0) == 5


def test_skips_log_like_text_but_keeps_utf16_notes(tmp_path: Path) -> None:
    root = tmp_path / "资料"
    root.mkdir()
    log_text = "\n".join(
        f"2026-10-23 09:1{i}:00 INFO 服务启动完成，端口 7490" for i in range(10)
    )
    (root / "app.txt").write_text(log_text, encoding="utf-8")
    (root / "trace.txt").write_text(
        "Traceback (most recent call last):\n  File \"a.py\", line 1\nValueError: boom\n",
        encoding="utf-8",
    )
    (root / "markdown表格.md").write_text(
        "\n".join(
            [
                "军队选拔补充预备役人员政治考核表",
                "",
                "| 姓名 | 刘凯 | 出生日期 | 1985.10.21 |",
                "| --- | --- | --- | --- |",
                "| 政治面貌 | 群众 | 民族 | 汉族 |",
                "| 文化程度 | 本科 | 婚姻状况 | 已婚 |",
                "| 宗教信仰 | 无 | 籍贯 | 合肥 |",
                "",
                "以上信息由本人填写，情况属实。",
            ]
        ),
        encoding="utf-8",
    )
    (root / "utf16笔记.md").write_text(
        "这是一份 UTF-16 编码的会议纪要。\n第二段内容。\n", encoding="utf-16"
    )

    result = _scan(root)
    kept = {Path(item.path).name for item in result.items}

    assert "app.txt" not in kept
    assert "trace.txt" not in kept
    assert {"markdown表格.md", "utf16笔记.md"} <= kept
    assert result.skipped_reasons.get("log_content", 0) == 2


def test_nested_folder_named_like_system_dir_is_kept(tmp_path: Path) -> None:
    root = tmp_path / "home"
    (root / "项目" / "Windows").mkdir(parents=True)
    (root / "项目" / "Windows" / "说明.txt").write_text(
        "项目自带的同名目录，是用户资料。" * 10, encoding="utf-8"
    )
    (root / "项目" / "logs").mkdir(parents=True)
    (root / "项目" / "logs" / "运行日志.txt").write_text(
        "\n".join(f"2026-10-23 09:1{i}:00 INFO started" for i in range(10)),
        encoding="utf-8",
    )

    result = _scan(root)
    kept = {Path(item.path).name for item in result.items}

    assert "说明.txt" in kept
    assert "运行日志.txt" not in kept


def test_drive_scan_limits_depth() -> None:
    from mkb_core.service.scan import MAX_DEPTH_AT_DRIVE_ROOT, _dir_skip_reason

    shallow = _dir_skip_reason(
        Path("D:/工作/资料"), scan_root=Path("D:/"), drive_scan=True, depth=2
    )
    deep = _dir_skip_reason(
        Path("D:/a/b/c/d/e/f/g/h/i/j/k/l/m/n"),
        scan_root=Path("D:/"),
        drive_scan=True,
        depth=MAX_DEPTH_AT_DRIVE_ROOT + 1,
    )

    assert shallow is None
    assert deep == "too_deep"
