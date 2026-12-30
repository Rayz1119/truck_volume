import argparse
import logging
import os  # 新增：用于路径操作
import smtplib
import socket
import shutil  # 可选：用于磁盘空间检查
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.header import Header
from logging.handlers import RotatingFileHandler
from typing import List, Dict, Optional

import psutil


# ==================== 配置数据类 ====================
@dataclass
class MonitorConfig:
    """
    内存监控器的配置参数
    """
    device_id: str = "SRV-DEFAULT"
    threshold: float = 90.0
    recovery: float = 85.0
    interval: int = 5
    log_file: str = "memory_monitor.log"
    max_log_size: int = 5 * 1024 * 1024  # 5MB
    backup_count: int = 3
    enable_email: bool = False
    smtp_server: str = "smtp.qq.com"    # SMTP服务器地址，例如：Gmail为smtp.gmail.com，QQ为smtp.qq.com
    smtp_port: int = 587    # SMTP端口，Gmail为587 (STARTTLS)，QQ为587
    # 凭据不写入代码：通过环境变量或命令行参数提供
    email_addr: str = os.environ.get("LIDAR_MONITOR_EMAIL", "")
    email_password: str = os.environ.get("LIDAR_MONITOR_EMAIL_PASSWORD", "")
    recipient: str = os.environ.get("LIDAR_MONITOR_EMAIL_RECIPIENT", "")

    def __post_init__(self):
        if self.threshold <= 0 or self.threshold > 100:
            raise ValueError("threshold 必须在 (0, 100] 范围内")
        if self.recovery <= 0 or self.recovery >= 100:
            raise ValueError("recovery 必须在 (0, 100) 范围内")
        if self.recovery >= self.threshold:
            raise ValueError("recovery 必须小于 threshold")
        if self.interval < 1:
            raise ValueError("interval 必须 ≥ 1 秒")
        if self.max_log_size < 1024:
            raise ValueError("max_log_size 太小，建议至少 1KB")


# ==================== 内存监控器类 ====================
class MemoryMonitor:
    """
    内存使用率监控器
    支持设备ID、阈值告警、日志轮转、邮件通知、自动创建日志目录。
    """

    def __init__(self, config: MonitorConfig):
        self.config = config
        self.last_logged_percent = 0
        self.was_above_threshold = False
        self.logger = self._setup_logging()
        

    def _setup_logging(self) -> logging.Logger:
        """配置日志记录器，自动创建日志目录"""
        logger = logging.getLogger(f'MemoryMonitor_{self.config.device_id}')
        logger.setLevel(logging.INFO)

        if not logger.handlers:
            log_dir = os.path.dirname(self.config.log_file)
            # 确保目录存在（如果路径是文件名，则 log_dir 为空）
            if log_dir and not os.path.exists(log_dir):
                try:
                    os.makedirs(log_dir, exist_ok=True)
                    print(f"📁 已自动创建日志目录: {log_dir}")
                except Exception as e:
                    error_msg = f"无法创建日志目录 '{log_dir}': {str(e)}"
                    print(f"❌ {error_msg}")
                    raise RuntimeError(error_msg)

            # 可选：检查磁盘空间（示例：至少保留 100MB）
            try:
                if log_dir:
                    total, used, free = shutil.disk_usage(log_dir)
                    if free < 100 * 1024 * 1024:  # 小于 100MB
                        warning = f"⚠️ 日志目录可用空间不足: {free / (1024**3):.2f} GB"
                        print(warning)
                        logger.warning(warning)
            except Exception:
                pass  # 忽略磁盘检查失败

            # 创建日志处理器
            try:
                handler = RotatingFileHandler(
                    self.config.log_file,
                    maxBytes=self.config.max_log_size,
                    backupCount=self.config.backup_count,
                    encoding='utf-8'
                )
                formatter = logging.Formatter(
                    '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
                    datefmt='%Y-%m-%d %H:%M:%S'
                )
                handler.setFormatter(formatter)
                logger.addHandler(handler)
            except Exception as e:
                error_msg = f"无法创建日志文件 '{self.config.log_file}': {str(e)}"
                print(f"❌ {error_msg}")
                raise RuntimeError(error_msg)

        return logger

    def _print_startup_info(self):
        """打印启动信息"""
        print(f"🚀 内存监控程序启动...")
        print(f"设备ID: {self.config.device_id}")
        print(f"警报阈值: ≥{self.config.threshold}%")
        print(f"恢复阈值: <{self.config.recovery}%")
        print(f"检查间隔: {self.config.interval}秒")
        print(f"邮件通知: {'启用' if self.config.enable_email else '禁用'}")
        if self.config.enable_email:
            print(f"SMTP: {self.config.smtp_server}:{self.config.smtp_port}")
            print(f"发件人: {self.config.email_addr}")
            print(f"收件人: {self.config.recipient}")
        print(f"主日志文件: {self.config.log_file}")
        print(f"日志轮转: 单文件≤{self.config.max_log_size/(1024*1024):.1f}MB, 最多保留{self.config.backup_count+1}个文件")
        print("按 Ctrl+C 停止监控...\n")

        startup_msg = (f"内存监控程序启动 [设备ID: {self.config.device_id}], "
                       f"阈值≥{self.config.threshold}%, 恢复<{self.config.recovery}%, "
                       f"日志轮转: ≤{self.config.max_log_size/(1024*1024):.1f}MB/{self.config.backup_count+1}files")
        self.logger.info(startup_msg)

    def _get_memory_info(self):
        memory = psutil.virtual_memory()
        return {
            'total': memory.total,
            'available': memory.available,
            'used': memory.used,
            'percent': memory.percent,
            'timestamp': datetime.now()
        }

    def _get_top_memory_processes(self, n=10):
        """获取内存占用最高的前 N 个进程（含完整命令行）"""
        processes = []
        for proc in psutil.process_iter(['pid', 'name', 'memory_info', 'cmdline']):
            try:
                pid = proc.info['pid']
                name = proc.info['name'] or f"Unknown_{pid}"
                cmdline = proc.info['cmdline']
                full_cmd = ' '.join(cmdline) if cmdline else f"[No cmdline] {name}"
                if len(full_cmd) > 200:
                    full_cmd = full_cmd[:197] + "..."
                memory_mb = proc.info['memory_info'].rss / (1024 * 1024)
                processes.append({
                    'pid': pid,
                    'name': name,
                    'cmdline': full_cmd,
                    'memory_mb': round(memory_mb, 2)
                })
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                pass
        return sorted(processes, key=lambda x: x['memory_mb'], reverse=True)[:n]
    def _get_top_memory_processes2(self, n=10):
        """获取内存占用最高的前 N 个进程（含完整命令行）"""
        processes = [None for i in range(n)]
        for proc in psutil.process_iter(['pid', 'name', 'memory_info', 'cmdline']):
            try:
                pid = proc.info['pid']
                name = proc.info['name'] or f"Unknown_{pid}"
                cmdline = proc.info['cmdline']
                full_cmd = ' '.join(cmdline) if cmdline else f"[No cmdline] {name}"
                if len(full_cmd) > 200:
                    full_cmd = full_cmd[:197] + "..."
                memory_mb = round(proc.info['memory_info'].rss / (1024 * 1024), 2)
                for i in range(9, -1, -1):
                    if 0 == i:
                        if not processes[i] or memory_mb > processes[i]['memory_mb']:
                            processes[i] = {
                                'pid': pid,
                                'name': name,
                                'cmdline': full_cmd,
                                'memory_mb': memory_mb
                            }
                            break
                        continue
                    if not processes[i] or memory_mb > processes[i]['memory_mb']:
                        if not processes[i - 1]:
                            continue
                        if memory_mb < processes[i - 1]['memory_mb']:
                            processes[i] = {
                                'pid': pid,
                                'name': name,
                                'cmdline': full_cmd,
                                'memory_mb': memory_mb
                            }
                            break
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                pass
        return processes
    @staticmethod
    def _format_memory_size(bytes_value):
        for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
            if bytes_value < 1024.0:
                return f"{bytes_value:.2f} {unit}"
            bytes_value /= 1024.0
        return f"{bytes_value:.2f} PB"

    def _send_email(self, subject: str, body: str) -> bool:
        if not self.config.enable_email:
            return False
        try:
            msg = MIMEMultipart()
            msg['From'] = self.config.email_addr
            msg['To'] = self.config.recipient
            msg['Subject'] = Header(subject, 'utf-8')
            msg.attach(MIMEText(body, 'plain', 'utf-8'))

            server = smtplib.SMTP(self.config.smtp_server, self.config.smtp_port)
            server.starttls()
            server.login(self.config.email_addr, self.config.email_password)
            server.sendmail(self.config.email_addr, self.config.recipient, msg.as_string())
            server.quit()
            print(f"📧 邮件已发送: {subject}")
            return True
        except Exception as e:
            error_msg = f"邮件发送失败: {str(e)}"
            print(error_msg)
            self.logger.error(error_msg)
            return False

    def _format_log_for_email(self, mem_info, top_processes, event_type="high_load", peak_percent=None):
        timestamp = mem_info['timestamp'].strftime('%Y-%m-%d %H:%M:%S')
        current_percent = mem_info['percent']
        device_header = f"[设备ID: {self.config.device_id}]"

        if event_type == "high_load":
            subject = f"🚨 {device_header} 高负载警报: 内存 {int(current_percent)}%"
            body = (
                f"【内存监控系统】{device_header}\n"
                f"============================\n"
                f"设备ID: {self.config.device_id}\n"
                f"主机名: {socket.gethostname()}\n"
                f"IP地址: {self._get_local_ip()}\n"
                f"触发时间: {timestamp}\n"
                f"事件类型: 内存使用率过高\n"
                f"当前使用率: {current_percent:.1f}%\n"
                f"总内存: {self._format_memory_size(mem_info['total'])}\n"
                f"已用内存: {self._format_memory_size(mem_info['used'])}\n"
                f"可用内存: {self._format_memory_size(mem_info['available'])}\n\n"
                f"内存占用最高的10个进程:\n"
            )
            for i, proc in enumerate(top_processes, 1):
                body += f"  {i}. [{proc['pid']}] {proc['memory_mb']} MB\n"
                body += f"     └─ {proc['cmdline']}\n"
        else:
            subject = f"✅ {device_header} 系统恢复: 内存降至 {current_percent:.1f}%"
            body = (
                f"【内存监控系统】{device_header}\n"
                f"============================\n"
                f"设备ID: {self.config.device_id}\n"
                f"主机名: {socket.gethostname()}\n"
                f"恢复时间: {timestamp}\n"
                f"事件类型: 内存压力已缓解\n"
                f"当前使用率: {current_percent:.1f}%\n"
                f"可用内存: {self._format_memory_size(mem_info['available'])}\n"
            )
            if peak_percent:
                body += f"峰值记录: {peak_percent}%\n"
            body += "\n系统已恢复正常负载。"
        return subject, body

    @staticmethod
    def _get_local_ip():
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except Exception:
            return "无法获取IP"

    def _handle_high_load(self, mem_info, top_processes):
        new_log_point = int(mem_info['percent'])
        self.last_logged_percent = new_log_point

        log_message = (
            f"{self.config.device_id} ⚠️ 高负载记录: {new_log_point}%\n"
            f"  总内存: {self._format_memory_size(mem_info['total'])}\n"
            f"  已用内存: {self._format_memory_size(mem_info['used'])}\n"
            f"  可用内存: {self._format_memory_size(mem_info['available'])}\n"
            f"  时间: {mem_info['timestamp'].strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"  高内存进程 Top 10:\n"
        )
        for i, proc in enumerate(top_processes, 1):
            log_message += f"    {i}. [{proc['pid']}] {proc['memory_mb']} MB → {proc['cmdline']}\n"

        self.logger.warning(log_message.strip())
        print(f"📈 {self.config.device_id} 高负载记录: {new_log_point}% - 已记录")

        if self.config.enable_email:
            email_subject, email_body = self._format_log_for_email(mem_info, top_processes, "high_load")
            self._send_email(email_subject, email_body)

        self.was_above_threshold = True

    def _handle_recovery(self, mem_info):
        recovery_message = (
            f"{self.config.device_id} ✅ 内存使用恢复正常: {mem_info['percent']:.1f}%\n"
            f"  恢复时间: {mem_info['timestamp'].strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"  当前可用内存: {self._format_memory_size(mem_info['available'])}\n"
            f"  （之前最高记录: {self.last_logged_percent}%）"
        )
        self.logger.info(recovery_message)
        print(f"🎉 {self.config.device_id} 恢复正常: {mem_info['percent']:.1f}% - 系统压力已缓解")

        if self.config.enable_email:
            email_subject, email_body = self._format_log_for_email(
                mem_info, [], "recovery", peak_percent=self.last_logged_percent
            )
            self._send_email(email_subject, email_body)

        self.was_above_threshold = False

    def run(self):
        """启动监控循环"""
        self._print_startup_info()
        try:
            while True:
                mem_info = self._get_memory_info()
                current_percent = mem_info['percent']

                if current_percent >= self.config.threshold and current_percent >= self.last_logged_percent + 1.0:
                    top_processes = self._get_top_memory_processes(10)
                    self._handle_high_load(mem_info, top_processes)

                elif current_percent < self.config.recovery and self.was_above_threshold:
                    self._handle_recovery(mem_info)

                else:
                    if current_percent >= self.config.threshold:
                        self.was_above_threshold = True

                time.sleep(self.config.interval)

        except KeyboardInterrupt:
            if self.was_above_threshold:
                final_percent = self._get_memory_info()['percent']
                status_msg = f"{self.config.device_id} 内存监控程序停止，停止时仍处于高负载状态（约 {final_percent:.1f}%）"
                self.logger.info(status_msg)
                print(f"⚠️ {self.config.device_id} 程序停止，系统仍处于高负载状态，请注意。")
            else:
                self.logger.info(f"{self.config.device_id} 内存监控程序正常停止")
                print(f"\n{self.config.device_id} 内存监控程序已停止。")

        except Exception as e:
            error_msg = f"{self.config.device_id} 监控程序发生未预期错误: {str(e)}"
            self.logger.error(error_msg)
            print(error_msg)


# ==================== 参数解析与主函数 ====================
def create_argument_parser():
    parser = argparse.ArgumentParser(
        description="内存使用率监控工具，支持邮件告警、设备ID标识和日志轮转。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
使用示例:
  %(prog)s --device-id WEB-SERVER-01 --threshold 85 --email-enable
  %(prog)s --device-id DB-Master --log-size 10485760 --backup-count 5
  %(prog)s --no-email --interval 10
        """
    )
    parser.add_argument('--device-id', default='SRV-DEFAULT', help='设备唯一标识符 (默认: SRV-DEFAULT)')
    parser.add_argument('--threshold', type=float, default=90.0, help='内存使用率告警阈值 (默认: 90.0)')
    parser.add_argument('--recovery', type=float, default=85.0, help='内存使用率恢复阈值 (默认: 85.0)')
    parser.add_argument('--interval', type=int, default=5, help='检查间隔（秒）(默认: 5)')
    parser.add_argument('--log-file', default='memory_monitor.log', help='主日志文件路径 (默认: memory_monitor.log)')
    parser.add_argument('--log-size', type=int, default=5 * 1024 * 1024, help='单个日志文件最大字节数 (默认: 5MB)')
    parser.add_argument('--backup-count', type=int, default=3, help='保留的备份日志文件数量 (默认: 3)')
    parser.add_argument('--email-enable', action='store_true', help='启用邮件通知 (默认: 禁用)')
    parser.add_argument('--smtp-server', default='smtp.qq.com', help='SMTP服务器地址 (默认: smtp.qq.com)')
    parser.add_argument('--smtp-port', type=int, default=587, help='SMTP端口 (默认: 587)')
    parser.add_argument('--email-addr', type=str, help='发件人邮箱地址')
    parser.add_argument('--email-password', type=str, help='发件人邮箱授权码')
    parser.add_argument('--recipient', default='', help='收件人邮箱地址')

    email_group = parser.add_mutually_exclusive_group()
    email_group.add_argument('--no-email', action='store_true', help='明确禁用邮件通知')

    return parser


def main():
    try:
        import psutil
    except ImportError:
        print("错误: 未找到 'psutil' 库。请先安装: pip install psutil")
        exit(1)

    parser = create_argument_parser()
    args = parser.parse_args()

    config = MonitorConfig(
        device_id=args.device_id,
        threshold=args.threshold,
        recovery=args.recovery,
        interval=args.interval,
        log_file=args.log_file,
        max_log_size=args.log_size,
        backup_count=args.backup_count,
        enable_email=args.email_enable and not args.no_email,
        # smtp_server=args.smtp_server,
        # smtp_port=args.smtp_port,
        # email_addr=args.email_addr,
        # email_password=args.email_password,
        # recipient=args.recipient
    )
    if args.smtp_server:
        config.smtp_server = args.smtp_server
    if args.smtp_port:
        config.smtp_port = args.smtp_port
    if args.email_addr:
        config.email_addr = args.email_addr
    if args.email_password:
        config.email_password = args.email_password
    if args.recipient:
        config.recipient = args.recipient
    try:
        monitor = MemoryMonitor(config)
        monitor.run()
    except Exception as e:
        print(f"❌ 启动失败: {e}")
        exit(1)


if __name__ == "__main__":
    main()
