# MetadataEnhancer - 装饰器模式实现
from abc import ABC, abstractmethod
from mutagen.easyid3 import EasyID3
from mutagen.id3 import ID3, APIC
from mutagen.mp4 import MP4, MP4Cover
import requests
import os
import json
from datetime import datetime

class AudioFileComponent(ABC):
    """音频文件组件抽象基类"""
    
    @abstractmethod
    def process(self):
        """处理音频文件"""
        pass

class BasicAudioFile(AudioFileComponent):
    """基础音频文件（被装饰者）"""
    
    def __init__(self, file_path: str):
        self.file_path = file_path
        
    def process(self):
        """基础处理：验证文件存在"""
        if not os.path.exists(self.file_path):
            raise FileNotFoundError(f"文件不存在: {self.file_path}")
        return self.file_path

class AudioDecorator(AudioFileComponent):
    """音频装饰器抽象类"""
    
    def __init__(self, component: AudioFileComponent):
        self._component = component
        
    @abstractmethod
    def process(self):
        pass

class MetadataDecorator(AudioDecorator):
    """元数据装饰器：添加标题、艺术家等信息"""
    
    def __init__(self, component: AudioFileComponent, metadata: dict):
        super().__init__(component)
        self.metadata = metadata
        
    def process(self):
        """添加基础元数据"""
        file_path = self._component.process()
        
        try:
            ext = os.path.splitext(file_path)[1].lower()
            
            if ext in ['.mp3']:
                # MP3文件使用ID3标签
                try:
                    audio = EasyID3(file_path)
                except:
                    # 如果文件没有ID3标签，创建一个
                    audio = EasyID3()
                    
                if self.metadata.get('title'):
                    audio['title'] = self.metadata['title']
                if self.metadata.get('uploader'):
                    audio['artist'] = self.metadata['uploader']
                if self.metadata.get('album'):
                    audio['album'] = self.metadata['album']
                    
                audio.save(file_path)
                
            elif ext in ['.m4a', '.mp4']:
                # M4A/MP4文件使用MP4标签
                audio = MP4(file_path)
                
                if self.metadata.get('title'):
                    audio['\xa9nam'] = self.metadata['title']
                if self.metadata.get('uploader'):
                    audio['\xa9ART'] = self.metadata['uploader']
                if self.metadata.get('album'):
                    audio['\xa9alb'] = self.metadata['album']
                    
                audio.save()
                
        except Exception as e:
            print(f"添加元数据失败: {e}")
            
        return file_path

class CoverArtDecorator(AudioDecorator):
    """封面装饰器：下载并嵌入封面图片"""
    
    def __init__(self, component: AudioFileComponent, thumbnail_url: str):
        super().__init__(component)
        self.thumbnail_url = thumbnail_url
        
    def process(self):
        """下载并嵌入封面"""
        file_path = self._component.process()
        
        if not self.thumbnail_url:
            return file_path
            
        try:
            # 下载封面图片
            response = requests.get(self.thumbnail_url, timeout=10)
            if response.status_code == 200:
                cover_data = response.content
                
                ext = os.path.splitext(file_path)[1].lower()
                
                if ext in ['.mp3']:
                    # MP3文件嵌入封面
                    audio = ID3(file_path)
                    audio['APIC'] = APIC(
                        encoding=3,
                        mime='image/jpeg',
                        type=3,  # Cover (front)
                        desc='Cover',
                        data=cover_data
                    )
                    audio.save()
                    
                elif ext in ['.m4a', '.mp4']:
                    # M4A/MP4文件嵌入封面
                    audio = MP4(file_path)
                    audio['covr'] = [MP4Cover(cover_data, imageformat=MP4Cover.FORMAT_JPEG)]
                    audio.save()
                    
        except Exception as e:
            print(f"添加封面失败: {e}")
            
        return file_path

class LyricDecorator(AudioDecorator):
    """歌词装饰器：添加歌词信息（可选扩展）"""
    
    def __init__(self, component: AudioFileComponent, lyric_text: str):
        super().__init__(component)
        self.lyric_text = lyric_text
        
    def process(self):
        """添加歌词"""
        file_path = self._component.process()
        
        # 歌词功能作为未来扩展，这里仅做占位
        # 可以将歌词保存为同名.lrc文件或嵌入到音频标签中
        
        return file_path


class JsonMetadataDecorator(AudioDecorator):
    """JSON 旁挂文件装饰器：在音频文件同目录生成结构化 JSON 元数据文件。

    生成的 .json 文件与媒体文件同名，包含 BV 号、UP 主、时长、
    下载时间等完整字段，即使脱离本软件也可被其他工具读取。
    """

    def __init__(self, component: AudioFileComponent, metadata: dict, source_url: str = ''):
        super().__init__(component)
        self.metadata = metadata
        self.source_url = source_url

    def process(self):
        file_path = self._component.process()
        write_json_sidecar(file_path, self.metadata, self.source_url)
        return file_path


# ─── 独立工具函数（供视频/音频通用调用）────────────────────────────

def write_json_sidecar(file_path: str, metadata: dict, source_url: str = '') -> str:
    """在媒体文件同目录下生成同名 .json 元数据旁挂文件（方案 2）。

    无论是音频还是视频，下载完成后均可调用此函数，实现元数据与
    软件数据库解耦——即使脱离本软件，JSON 文件也能独立描述资源。

    Args:
        file_path:   媒体文件的绝对路径
        metadata:    解析阶段获取的元数据字典
        source_url:  视频原始 URL（用于 source_url 字段）

    Returns:
        生成的 JSON 文件路径
    """
    # 将 JSON 存入媒体目录的兄弟目录 metadata/，与媒体文件分开保存
    # 例如：videos/foo.mp4 → metadata/foo.json
    media_dir = os.path.dirname(os.path.abspath(file_path))
    base_dir = os.path.dirname(media_dir)
    json_dir = os.path.join(base_dir, 'metadata')
    os.makedirs(json_dir, exist_ok=True)
    json_path = os.path.join(json_dir, os.path.splitext(os.path.basename(file_path))[0] + '.json')

    try:
        file_size_bytes = os.path.getsize(file_path) if os.path.exists(file_path) else 0
        file_size_mb = round(file_size_bytes / (1024 * 1024), 2) if file_size_bytes else 0
    except OSError:
        file_size_mb = 0

    data = {
        'bv_id':         metadata.get('video_id', ''),
        'title':         metadata.get('title', ''),
        'uploader':      metadata.get('uploader', ''),
        'duration':      metadata.get('duration', 0),
        'upload_date':   metadata.get('upload_date', ''),
        'thumbnail_url': metadata.get('thumbnail', ''),
        'source_url':    source_url or metadata.get('webpage_url', ''),
        'download_time': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'file_name':     os.path.basename(file_path),
        'file_size_mb':  file_size_mb,
    }

    try:
        with open(json_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"生成 JSON 旁挂文件失败: {e}")

    return json_path

def enhance_audio_file(file_path: str, metadata: dict, add_cover=True, source_url: str = ''):
    """
    便捷函数：使用装饰器模式增强音频文件
    Args:
        file_path:  音频文件路径
        metadata:   元数据字典（包含 title, uploader, thumbnail, video_id 等）
        add_cover:  是否添加封面（嵌入音频容器）
        source_url: 视频原始 URL，用于 JSON 旁挂文件的 source_url 字段
    Returns:
        处理后的文件路径
    """
    # 创建基础组件
    audio = BasicAudioFile(file_path)
    
    # 装饰层 1：写入标题/艺术家等文本元数据（mutagen 直写容器标签）
    audio = MetadataDecorator(audio, metadata)
    
    # 装饰层 2：从 B 站 CDN 下载封面并嵌入容器（如有缩略图 URL）
    if add_cover and metadata.get('thumbnail'):
        audio = CoverArtDecorator(audio, metadata['thumbnail'])

    # 装饰层 3：生成同名 JSON 旁挂文件（方案 2 · 跨系统可携带元数据）
    audio = JsonMetadataDecorator(audio, metadata, source_url)
    
    # 执行完整装饰链
    return audio.process()