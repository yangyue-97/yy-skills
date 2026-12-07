"""
ks3dl - 金山 Fantasy S3 文件下载工具
通过 krepo_v2 的授权体系 (fantasy-token + S3 AK/SK) 下载文件或目录

用法:
  python ks3dl.py <URL> [-o 输出路径] [--dir]

示例:
  python ks3dl.py "https://fs.dig.kso.net/#/s3/bucket/wps_package/.../file.dll"
  python ks3dl.py "https://fs.dig.kso.net/#/s3/bucket/wps_package/.../dir/" --dir -o ./out
"""

import argparse
import configparser
import base64
import os
import re
import json
import subprocess
import sys
import time
import hashlib
import hmac
import requests


class S3Client:
    """Fantasy S3 下载客户端，复用 krepo_v2 的授权体系"""

    def __init__(self):
        self.cfg_path = os.path.join(os.path.expanduser("~"), ".krepo", "config2.cfg")
        self._auth_retried = False
        self._load_config()

    def _load_config(self):
        if not os.path.exists(self.cfg_path):
            if not self._try_resetauth("未找到 krepo 配置文件"):
                sys.exit(1)

        config = configparser.ConfigParser()
        config.read(self.cfg_path)

        try:
            token_b64 = config.get("Auth", "token")
            self.token = base64.b64decode(token_b64).decode("utf-8")
        except Exception:
            if not self._try_resetauth("无法读取 token"):
                sys.exit(1)
            return

        self.s3_host = self._get_config(config, "Http", "s3_host", "s3.dig.kso.net")
        self.wgs_host = self._get_config(config, "Http", "wgs_host", "gs.dig.kso.net")
        self.ak = None
        self.sk = None

    def _try_resetauth(self, reason):
        """token 失效时自动执行 krepo-ng resetauth，成功后重新加载配置"""
        if self._auth_retried:
            print(f"错误: {reason}，且自动重新授权已尝试过，请手动执行 krepo-ng resetauth")
            return False
        self._auth_retried = True
        print(f"[授权] {reason}，正在自动执行 krepo-ng resetauth ...")
        try:
            result = subprocess.run(
                ["krepo-ng", "resetauth"],
                timeout=120,
            )
            if result.returncode != 0:
                print("错误: krepo-ng resetauth 执行失败")
                return False
            print("[授权] 重新授权成功，重新加载配置...")
            self._load_config()
            return True
        except FileNotFoundError:
            print("错误: 未找到 krepo-ng 命令，请确保已安装 krepo_v2")
            return False
        except subprocess.TimeoutExpired:
            print("错误: krepo-ng resetauth 超时")
            return False

    @staticmethod
    def _get_config(config, section, key, default):
        try:
            return config.get(section, key)
        except Exception:
            return default

    def _fetch_s3_key(self, endpoint):
        r = requests.get(
            f"https://{self.wgs_host}{endpoint}",
            headers={"fantasy-token": self.token},
            timeout=10
        )
        resp = r.json()
        if resp.get("success"):
            val = resp["data"]["value"]
            for _ in range(2):
                val = base64.b64decode(val).decode("utf-8")
            return val.strip("\n")
        msg = resp.get("message", "unknown error")
        if "token" in msg.lower() or resp.get("code") == 50100:
            if self._try_resetauth("token 已失效"):
                return self._fetch_s3_key(endpoint)
            sys.exit(1)
        return None

    def init_credentials(self):
        """获取 S3 AK/SK 凭证"""
        self.ak = self._fetch_s3_key("/gm/config/readAkConfig")
        self.sk = self._fetch_s3_key("/gm/config/readSkConfig")
        if not (self.ak and self.sk):
            print("错误: 获取 S3 AK/SK 失败")
            sys.exit(1)

    def _sign(self, ts):
        sign_data = f"&ts={ts}&secretKey={self.sk}"
        signature = hmac.new(
            self.sk.encode(), sign_data.encode(), hashlib.sha256
        ).hexdigest().upper()
        return f"{self.ak}:{signature}"

    def _make_headers(self):
        ts = str(int(time.time() * 1000))
        return {
            "Authorization": self._sign(ts),
            "Authorization_date": ts,
            "Content-Type": "application/json"
        }

    def get_presigned_url(self, bucket_name, file_path):
        """获取文件的预签名下载 URL"""
        body = json.dumps({"bucketName": bucket_name, "filePath": file_path})
        resp = requests.post(
            f"https://{self.s3_host}/business-server/api/v1/bucketNode/file/getAccessPreSignedUrl",
            headers=self._make_headers(),
            data=body,
            timeout=10
        )
        result = resp.json()
        if not result.get("success"):
            return None, result.get("msg", "unknown error")
        return result["data"], None

    def list_files(self, bucket_name, parent_path, page=1, page_size=200):
        """列出目录下的所有文件"""
        params = {
            "bucketName": bucket_name,
            "parentPath": parent_path,
            "current": page,
            "size": page_size
        }
        resp = requests.get(
            f"https://{self.s3_host}/business-server/api/v2/bucketNode/pageSearchObjects",
            params=params,
            headers=self._make_headers(),
            timeout=30
        )
        result = resp.json()
        if not result.get("success"):
            return None, result.get("msg", "unknown error")
        return result.get("data", []), None

    def download_file(self, bucket_name, file_path, output_path):
        """下载单个文件"""
        download_url, err = self.get_presigned_url(bucket_name, file_path)
        if err:
            print(f"  获取下载链接失败: {err}")
            return False

        response = requests.get(download_url, stream=True, timeout=600)
        if response.status_code != 200:
            print(f"  HTTP 错误: {response.status_code}")
            return False

        total = int(response.headers.get("content-length", 0))
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        downloaded = 0

        with open(output_path, "wb") as f:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                f.write(chunk)
                downloaded += len(chunk)
                if total > 0:
                    pct = downloaded * 100 / total
                    bar_len = 30
                    filled = int(bar_len * downloaded / total)
                    bar = "#" * filled + "-" * (bar_len - filled)
                    print(
                        f"\r  [{bar}] {pct:.0f}% "
                        f"({downloaded/1024/1024:.1f}/{total/1024/1024:.1f} MB)",
                        end="", flush=True
                    )
        print()
        return True

    def download_dir(self, bucket_name, dir_path, output_dir):
        """下载整个目录"""
        if not dir_path.endswith("/"):
            dir_path += "/"

        print("  列出目录文件...")
        all_files = []
        page = 1
        while True:
            files, err = self.list_files(bucket_name, dir_path, page=page)
            if err:
                print(f"  列目录失败: {err}")
                return False
            if not files:
                break
            all_files.extend(files)
            page += 1

        if not all_files:
            print("  目录为空或不存在")
            return False

        print(f"  共 {len(all_files)} 个文件")
        os.makedirs(output_dir, exist_ok=True)

        success_count = 0
        fail_count = 0

        for i, file_data in enumerate(all_files, 1):
            name = file_data["name"]
            download_url = file_data.get("preDownloadUrl")
            file_sub_path = file_data.get("filePath", "")

            if file_sub_path:
                relative = file_sub_path.split(dir_path)[-1]
                relative_dir = os.path.dirname(relative)
                local_dir = os.path.join(output_dir, relative_dir) if relative_dir else output_dir
            else:
                local_dir = output_dir

            os.makedirs(local_dir, exist_ok=True)
            local_path = os.path.join(local_dir, name)

            print(f"\r  [{i}/{len(all_files)}] {name:<40}", end="", flush=True)

            if download_url:
                try:
                    r = requests.get(download_url, stream=True, timeout=300)
                    if r.status_code == 200:
                        with open(local_path, "wb") as f:
                            for chunk in r.iter_content(chunk_size=1024 * 1024):
                                f.write(chunk)
                        success_count += 1
                    else:
                        fail_count += 1
                except Exception:
                    fail_count += 1
            else:
                fail_count += 1

        print(f"\n  完成: 成功 {success_count}, 失败 {fail_count}")
        return fail_count == 0


def parse_s3_url(url):
    """
    解析 Fantasy S3 URL
    返回 (bucket_name, file_path) 或 (None, None)
    """
    match = re.match(r".*/bucket/([^/]+)/(.*?)/?$", url)
    if not match:
        return None, None
    return match.group(1), match.group(2)


def main():
    parser = argparse.ArgumentParser(
        description="ks3dl - 金山 Fantasy S3 文件下载工具",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  %(prog)s "https://fs.dig.kso.net/#/s3/bucket/wps_package/.../file.dll"
  %(prog)s "https://fs.dig.kso.net/#/s3/bucket/wps_package/.../dir/" --dir -o ./out
        """
    )
    parser.add_argument("url", help="Fantasy S3 URL (支持 fs.dig.kso.net 格式)")
    parser.add_argument("-o", "--output", help="输出路径 (文件路径或目录)")
    parser.add_argument("--dir", action="store_true", help="下载整个目录")
    parser.add_argument("-q", "--quiet", action="store_true", help="安静模式")

    args = parser.parse_args()

    bucket, path = parse_s3_url(args.url)
    if not bucket:
        print(f"错误: 无法解析 URL: {args.url}")
        print("  支持格式: https://fs.dig.kso.net/#/s3/bucket/<bucket>/<path>")
        sys.exit(1)

    client = S3Client()
    if not args.quiet:
        print("[认证] 获取 S3 凭证...")
    client.init_credentials()
    if not args.quiet:
        print("  凭证获取成功")

    if args.dir:
        output_dir = args.output or os.path.basename(path.rstrip("/")) or "download"
        if not args.quiet:
            print(f"[下载目录] bucket={bucket}")
            print(f"  路径: {path}")
            print(f"  输出: {os.path.abspath(output_dir)}")
        success = client.download_dir(bucket, path, output_dir)
    else:
        filename = path.rsplit("/", 1)[-1]
        if args.output:
            if os.path.isdir(args.output) or args.output.endswith(os.sep) or args.output.endswith("/"):
                output_path = os.path.join(args.output, filename)
            else:
                output_path = args.output
        else:
            output_path = os.path.join(".", filename)

        if not args.quiet:
            print(f"[下载文件] bucket={bucket}")
            print(f"  路径: {path}")
            print(f"  输出: {os.path.abspath(output_path)}")
        success = client.download_file(bucket, path, output_path)

        if success:
            size = os.path.getsize(output_path)
            print(f"  下载成功: {os.path.abspath(output_path)} ({size:,} bytes)")

    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
