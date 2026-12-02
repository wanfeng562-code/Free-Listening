# 封装下载/转码任务的后台线程
# 继承QThread，在独立线程中执行耗时操作
# 定义多个pyqtSignal，实时通知UI层
# 调用Adapter,Strategy,Decorator等核心组件完成任务

import os
from PyQt6.QtCore import QThread, pyqtSignal


class TaskCancelled(Exception):
    pass

class TaskThread(QThread):
    # 信号定义
    progress_changed = pyqtSignal(int)  # 进度更新，参数为当前进度百分比
    status_updated = pyqtSignal(str)       # 状态更新，参数为状态信息
    phase_changed = pyqtSignal(str) # 阶段切换，解析/下载/装饰
    task_finished = pyqtSignal(dict) # 任务完成，参数为结果数据
    task_failed = pyqtSignal(str)   # 任务失败，参数为错误信息
    task_cancelled = pyqtSignal()

    def __init__(self, task_config: dict):
        '''初始化函数'''
        super().__init__()  # 调用父类的构造函数
        self._is_cancelled = False # 取消标志
        self.config = task_config  # 任务配置
        self._last_download_is_video = False  # 记录最后一次下载是否为视频

    def run(self):
        """线程主执行函数"""
        try:
            self._check_cancelled()
            # 阶段1：解析元数据
            # 阶段设为"解析中"，状态设为"正在解析视频信息..."，调用_parse_metadata方法获取视频信息
            self.phase_changed.emit("解析中")
            self.status_updated.emit("正在解析视频信息...")
            metadata = self._parse_metadata()
            self._check_cancelled()

            # 阶妵2：下载
            format_id = self.config.get('format_id', '')
            is_combined = bool(format_id and '+' in str(format_id))
            self.phase_changed.emit("下载中")
            if is_combined:
                self.status_updated.emit("正在下载并合并音视频...")
            else:
                self.status_updated.emit("正在下载音频...")
            download_result = self._download_audio(metadata)
            self._check_cancelled()
            file_path = download_result if isinstance(download_result, str) else download_result.get('file_path', download_result)

            # 阶妵3：装饰音频（仅纯音频文件）
            result_is_video = is_combined or self._last_download_is_video
            if self.config.get('add_metadata', True) and not result_is_video:
                self.phase_changed.emit("装饰中")
                self.status_updated.emit("正在补充音频元数据...")
                self._decorate(file_path, metadata)
            elif result_is_video:
                # 视频文件：FFmpegMetadata 已在下载阶段内嵌入容器标签，
                # 这里额外生成 JSON 旁挂文件（方案 2）
                self.phase_changed.emit("元数据")
                self.status_updated.emit("正在生成 JSON 元数据文件...")
                try:
                    from ..core.decorators import write_json_sidecar
                    write_json_sidecar(file_path, metadata, self.config.get('url', ''))
                    self.status_updated.emit("JSON 旁挂文件已生成")
                except Exception as e:
                    self.status_updated.emit(f"生成 JSON 失败（不影响使用）: {e}")
            # 完成
            self.task_finished.emit({
                'file_path': file_path,
                'metadata': metadata,
                'status': 'success',
                'is_video': result_is_video,
            })

        except TaskCancelled:
            self.task_cancelled.emit()
        except Exception as e:
            # 任务失败，发送失败信号
            self.task_failed.emit(str(e))

    def _parse_metadata(self):
        """调用yt-dlp适配器解析元数据并获取可用音频格式"""
        from ..core.adapter import YtDlpAdapter
        adapter = YtDlpAdapter()

        try:
            # 获取视频信息和可用格式列表
            self.progress_changed.emit(10)  # 解析开始
            metadata = adapter.get_available_formats(self.config['url'])
            self.progress_changed.emit(20)  # 解析完成

            # 如果没有指定格式，则自动选择最佳音频格式
            if not self.config.get('format_id'):
                audio_formats = metadata.get('audio_formats', [])

                if not audio_formats:
                    # 没有纯音频格式，使用bestaudio
                    self.status_updated.emit("未找到纯音频格式，将使用最佳音频流")
                    # 不设置format_id，让download_audio使用默认逻辑
                else:
                    # 选择比特率最高的音频格式（通常音质最好）
                    best_format = max(audio_formats, key=lambda x: x.get('abr', 0))
                    self.config['format_id'] = best_format['format_id']

                    format_info = f"{best_format['ext']} ({best_format.get('abr', 0)} kbps)"
                    self.status_updated.emit(f"已选择最佳音频格式: {format_info}")
            else:
                self.status_updated.emit(f"使用指定格式: {self.config['format_id']}")

            return metadata

        except Exception as e:
            raise Exception(f"解析视频信息失败: {str(e)}")

    def _download_audio(self, metadata):
        """直接下载音频文件"""
        from ..core.adapter import YtDlpAdapter
        adapter = YtDlpAdapter()

        # 定义进度回调函数，接收下载进度并发送信号更新UI
        def progress_callback(progress_dict):
            self._check_cancelled()
            status = progress_dict.get('status')

            if status == 'downloading':
                # 处理下载进度
                downloaded = progress_dict.get('downloaded_bytes', 0)
                total = progress_dict.get('total_bytes') or progress_dict.get('total_bytes_estimate', 0)
                percent = 0

                if total > 0:
                    percent = int((downloaded / total) * 100)
                    # 将进度映射到20-90区间（前20%给解析，后10%给装饰）
                    progress_value = 20 + int(percent * 0.7)
                    self.progress_changed.emit(progress_value)

                # 显示速度信息
                speed = progress_dict.get('speed', 0)
                if speed and speed > 0:
                    speed_kb = speed / 1024  # 转换为KB/s
                    if speed_kb > 1024:
                        speed_mb = speed_kb / 1024
                        speed_str = f"{speed_mb:.2f} MB/s"
                    else:
                        speed_str = f"{speed_kb:.2f} KB/s"

                    eta = progress_dict.get('eta', 0)
                    if eta:
                        self.status_updated.emit(f"下载中... {percent}% | 速度: {speed_str} | 剩余: {eta}秒")
                    else:
                        self.status_updated.emit(f"下载中... {percent}% | 速度: {speed_str}")

            elif status == 'finished':
                self.progress_changed.emit(90)
                self.status_updated.emit("下载完成，准备处理...")

        try:
            # 调用适配器下载音频
            result = adapter.download_audio(
                url=self.config['url'],
                save_path=self.config['save_path'],
                format_id=self.config.get('format_id'),
                prefer_ext=self.config.get('prefer_ext', 'm4a'),
                progress_hook=progress_callback
            )

            self.status_updated.emit(f"文件已保存: {os.path.basename(result['file_path'])}")
            self._last_download_is_video = result.get('is_video', False)
            return result['file_path']

        except TaskCancelled:
            raise
        except Exception as e:
            raise Exception(f"下载音频失败: {str(e)}")

    def _decorate(self, file_path: str, metadata: dict):
        """装饰音频文件：添加元数据、封面与 JSON 旁挂文件"""
        from ..core.decorators import enhance_audio_file

        try:
            self.status_updated.emit("正在添加元数据和封面...")

            # 使用装饰器模式增强音频文件（包含 JSON 旁挂层）
            enhanced_path = enhance_audio_file(
                file_path=file_path,
                metadata=metadata,
                add_cover=self.config.get('add_cover', True),
                source_url=self.config.get('url', ''),
            )

            self.status_updated.emit("元数据装饰完成！")
            return enhanced_path

        except Exception as e:
            # 装饰失败不影响主流程
            self.status_updated.emit(f"添加元数据失败（不影响使用）: {e}")
            return file_path

    def cancel(self):
        """取消任务"""
        self._is_cancelled = True
        self.status_updated.emit("任务已取消")
        if not self.isRunning():
            self.task_cancelled.emit()

    def _check_cancelled(self):
        if self._is_cancelled:
            raise TaskCancelled("任务已取消")

