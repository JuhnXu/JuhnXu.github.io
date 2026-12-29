#2. macOS 安装证书依赖
#在终端执行：
#python3 -m pip install --upgrade certifi
#3. 重新执行下载
#python3 tts_resource_reader.py 3859288411.json
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Extract and download external resources referenced by a Tabletop Simulator save JSON."""
import argparse
import hashlib
import json
import mimetypes
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

# TTS save fields commonly containing downloadable resources.
RESOURCE_FIELDS = {
    "URL", "FaceURL", "BackURL", "ImageURL", "ImageSecondaryURL",
    "AudioURL", "MeshURL", "DiffuseURL", "NormalURL", "ColliderURL",
    "MaterialURL", "PDFUrl", "SurfaceImageURL", "FrameImageURL",
    "FrameMetallicRoughnessURL", "FrameNormalURL",
}


def walk(value, path="$", parent_name=""):
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = f"{path}.{key}"
            if key in RESOURCE_FIELDS and isinstance(child, str) and child.strip():
                url = child.strip()
                if url.startswith(("http://", "https://")):
                    yield {"field": key, "path": child_path, "url": url}
            yield from walk(child, child_path, str(key))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from walk(child, f"{path}[{index}]", parent_name)


def safe_name(text):
    text = re.sub(r"[^\w.-]+", "_", text, flags=re.UNICODE).strip("._")
    return (text or "resource")[:70]


def extension_for(url, content_type=""):
    suffix = Path(urllib.parse.urlparse(url).path).suffix.lower()
    if suffix and re.fullmatch(r"\.[a-z0-9]{1,8}", suffix):
        return suffix
    ext = mimetypes.guess_extension(content_type.split(";", 1)[0].strip())
    return ext or ".bin"


def download_one(item, folder, timeout, ssl_context):
    url = item["url"]
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]
    field = safe_name(item["field"])
    # TTS CDN URLs often have no file extension; infer it from response headers.
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 TTSResourceReader/1.0"})
    with urllib.request.urlopen(req, timeout=timeout, context=ssl_context) as response:
        data = response.read()
        ext = extension_for(url, response.headers.get("Content-Type", ""))
    filename = f"{field}_{digest}{ext}"
    target = folder / filename
    target.write_bytes(data)
    return filename, len(data)


def main():
    parser = argparse.ArgumentParser(description="读取 Tabletop Simulator (TTS) 存档 JSON 并提取/下载资源")
    parser.add_argument("json_file", help="TTS 存档 JSON 文件路径")
    parser.add_argument("-o", "--output", default=None, help="资源输出目录，默认与 JSON 同级，目录名为 <JSON名>_resources")
    parser.add_argument("--list-only", action="store_true", help="只提取资源链接，不下载")
    parser.add_argument("--timeout", type=int, default=30, help="单个资源下载超时秒数，默认 30")
    parser.add_argument("--ca-bundle", default=None, help="指定 CA 证书文件路径，用于修复 SSL 证书验证失败")
    args = parser.parse_args()

    source = Path(args.json_file).expanduser()
    if not source.is_file():
        print(f"错误：找不到 JSON 文件：{source}", file=sys.stderr)
        return 2
    try:
        with source.open("r", encoding="utf-8-sig") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"JSON 读取失败：{exc}", file=sys.stderr)
        return 2

    found = list(walk(data))
    unique = {}
    for item in found:
        unique.setdefault(item["url"], item)
    items = list(unique.values())

    print(f"JSON：{source.name}")
    print(f"发现资源字段：{len(found)} 条；去重后 URL：{len(items)} 条")
    counts = {}
    for item in found:
        counts[item["field"]] = counts.get(item["field"], 0) + 1
    for field, count in sorted(counts.items()):
        print(f"  {field}: {count}")

    if args.list_only:
        for item in items:
            print(f"[{item['field']}] {item['path']}\n  {item['url']}")
        return 0

    output = Path(args.output).expanduser() if args.output else source.parent / f"{source.stem}_resources"
    output.mkdir(parents=True, exist_ok=True)
    # 保持 SSL 证书验证开启：优先使用用户指定证书，其次尝试 certifi，最后使用 Python 默认证书库。
    try:
        if args.ca_bundle:
            ssl_context = ssl.create_default_context(cafile=str(Path(args.ca_bundle).expanduser()))
        else:
            try:
                import certifi
                ssl_context = ssl.create_default_context(cafile=certifi.where())
                print(f"SSL 证书库：certifi ({certifi.where()})")
            except ImportError:
                ssl_context = ssl.create_default_context()
                print("SSL 证书库：Python 默认证书库（未安装 certifi）")
    except (OSError, ssl.SSLError) as exc:
        print(f"SSL 证书库初始化失败：{exc}", file=sys.stderr)
        return 2

    manifest = []
    success = failed = 0
    for index, item in enumerate(items, 1):
        print(f"[{index}/{len(items)}] 下载 {item['field']} ...", end=" ", flush=True)
        record = dict(item)
        try:
            filename, size = download_one(item, output, args.timeout, ssl_context)
            record.update(status="ok", file=filename, size=size)
            success += 1
            print(f"完成 ({size:,} bytes)")
        except Exception as exc:
            record.update(status="failed", error=str(exc))
            failed += 1
            print(f"失败：{exc}")
        manifest.append(record)
        time.sleep(0.05)

    manifest_path = output / "manifest.json"
    manifest_path.write_text(json.dumps({"source": str(source), "resources": manifest}, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n处理完成")
    print(f"成功：{success}，失败：{failed}")
    print(f"资源目录：{output.resolve()}")
    print(f"清单文件：{manifest_path.resolve()}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
