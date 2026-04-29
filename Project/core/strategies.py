# OutputFormatStrategies
from abc import ABC, abstractmethod
import subprocess

class ConvertStrategy(ABC):
    """策略模式: 转码策略基类"""
    
    @abstractmethod
    def convert(self,input_file: str, output_file: str, progress_callback=None):
        pass

class Mp3Strategy(ConvertStrategy):
    """MP3转码策略"""
    
    def convert(self,input_file: str, output_file: str,
    progress_callback=None):
        """ 使用ffmpeg命令行工具进行转码,将音频转换为MP3格式,支持进度回调"""
        cmd = [
            'ffmpeg', '-i', input_file,
            '-codec:a', 'libmp3lame',
            '-qscale:a', '2',
            output_file
        ]
        
        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True
        )
        
        # 解析 ffmpeg 输出，调用 progress_callback
        for line in process.stderr:
            if progress_callback and 'time=' in line:
                # 提取进度信息
                progress_callback(line)
        
        process.wait()
        return output_file