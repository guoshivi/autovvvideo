from dataclasses import dataclass,field,asdict
from pathlib import Path
import json,ipaddress
from .ai_endpoint import normalize_endpoint
from .voice_engines import check_doubao_endpoint
class ConfigError(ValueError):pass
@dataclass
class RuntimeConfig:
    host:str='127.0.0.1';port:int=8765;data_root:str='./data';nas_roots:list[str]=field(default_factory=lambda:['./materials']);output_root:str='./output'
    model_dir:str='';tts_model:str='';tools_dir:str='';font_path:str='';gpu_lock_path:str='./data/gpu.lock';project_src:str='.'
    ffmpeg:str='';ffprobe:str='';fdk_encoder:str='';tts_python:str='';embedding_python:str='';max_index_seconds:int=14400;max_stage_seconds:int=3600;min_free_bytes:int=1610612736;comfy_ports:list[int]=field(default_factory=list)
    # Optional trial engine.  Empty values keep all existing Qwen-only
    # configurations valid; production_validate deliberately does not require
    # these fields because Vox is an opt-in installation.
    voxcpm_python:str='';voxcpm_model:str='';voxcpm_cache:str='';filters_python:str=''
    ai_api_key:str='';ai_base_url:str='https://api.deepseek.com';ai_model:str='deepseek-chat'
    # GPU 预检阈值（可按机器覆盖：桌面常驻显存/利用率高的机器可放宽，默认值不变）
    gpu_busy_mem_mb:int=1500;gpu_busy_util:int=5
    # 豆包语音合成（火山引擎·云端）。留空则视为未启用：配音引擎选 doubao 时会
    # 明确提示去「豆包设置」填密钥，不影响 Vox 本地配音。
    doubao_tts_endpoint:str='https://openspeech.bytedance.com/api/v3/tts/unidirectional'
    doubao_tts_api_key:str='';doubao_tts_app_id:str='';doubao_tts_access_key:str=''
    doubao_tts_resource_id:str='seed-tts-2.0';doubao_tts_voice:str='zh_female_vv_uranus_bigtts'
    # 可选整合：ai-video-factory（Remotion 4 / 3:4 封面 / 侧链闪避 / 6维打分）。
    # 留空时自动探测同级 ../ai-video-factory；未安装完全不影响 autovvvideo 独立运行。
    factory_root:str='';factory_python:str=''
    @classmethod
    def from_dict(cls,d):
        unknown=set(d)-set(cls.__dataclass_fields__)
        if unknown:raise ConfigError(f'unknown config keys: {sorted(unknown)}')
        x=cls(**d);x.validate();return x
    @classmethod
    def load(cls,path):return cls.from_dict(json.loads(Path(path).read_text(encoding='utf-8-sig')))
    def validate(self):
        try:
            ip=ipaddress.ip_address(self.host)
            if ip.is_unspecified or ip.is_multicast:raise ValueError()
        except ValueError:raise ConfigError('host must be explicit IP address')
        if type(self.port) is not int or not 1<=self.port<=65535:raise ConfigError('port out of range')
        if not isinstance(self.nas_roots,list) or not self.nas_roots or any(not isinstance(x,str) or not x for x in self.nas_roots):raise ConfigError('nas_roots must be explicit nonempty paths')
        for k in ('max_index_seconds','max_stage_seconds'):
            if type(getattr(self,k)) is not int or getattr(self,k)<30:raise ConfigError(f'{k} must be >=30 integer')
        if type(self.min_free_bytes) is not int or self.min_free_bytes<100*1024*1024:raise ConfigError('min_free_bytes must be >=100MiB integer')
        try:normalize_endpoint(self.ai_base_url,bool(self.ai_api_key))
        except ValueError as e:raise ConfigError(str(e)) from None
        if self.ai_api_key and not isinstance(self.ai_api_key,str):raise ConfigError('ai_api_key must be a string')
        if not isinstance(self.ai_model,str) or not self.ai_model:raise ConfigError('ai_model must be a nonempty string')
        for k in ('voxcpm_python','voxcpm_model','voxcpm_cache','filters_python','factory_root','factory_python'):
            if not isinstance(getattr(self,k),str):raise ConfigError(f'{k} must be a string')
        for k in ('doubao_tts_api_key','doubao_tts_app_id','doubao_tts_access_key','doubao_tts_resource_id','doubao_tts_voice'):
            if not isinstance(getattr(self,k),str):raise ConfigError(f'{k} must be a string')
        for k in ('gpu_busy_mem_mb','gpu_busy_util'):
            if type(getattr(self,k)) is not int or getattr(self,k)<0:raise ConfigError(f'{k} must be a nonnegative integer')
        try:check_doubao_endpoint(self.doubao_tts_endpoint)
        except ValueError as e:raise ConfigError(str(e)) from None
        return self
    def production_validate(self):
        # tts_model / tts_python 属于已下线的 Qwen 配音环境，不再列为必填；
        # 字段仍然保留，方便老配置读写，但留空不影响启动。
        for k in ('model_dir','ffmpeg','ffprobe','fdk_encoder','embedding_python','font_path','gpu_lock_path'):
            if not getattr(self,k):raise ConfigError(f'production config missing {k}')
        if self.voxcpm_python or self.voxcpm_model:
            for k in ('voxcpm_python','voxcpm_model','voxcpm_cache'):
                if not getattr(self,k):raise ConfigError(f'Vox 已启用但缺少 {k}')
        return self
    def to_dict(self):return asdict(self)
