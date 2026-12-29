from dataclasses import dataclass,asdict
from pathlib import Path
from typing import Optional
import math
from .voice_engines import is_clone_voice_id
from .voice_engines import DOUBAO_VOICE_RE as _DOUBAO_VOICE_RE
from .pronunciation import normalize_rules
from .subtitles import SUBTITLE_STYLES
from .flower_text import STYLES as FLOWER_STYLES
from .motion import PRESETS as MOTION_PRESETS
from . import packs as _packs
from .factory_bridge import STYLE_IDS as _FACTORY_STYLES, ACCENT_IDS as _FACTORY_ACCENTS

_DEDUP={'off','light','double'}
_SPEAKERS={'Serena','Vivian','Uncle_Fu','Ryan','Aiden','Ono_Anna','Sohee','Eric','Dylan'}
_VOICE_ENGINES={'vox','doubao'}
_VOX_VOICES={'natural_female','bright_female','calm_male','story_female'}
_COVER_MODES={'auto','frame','file'}
_CARD_KINDS={'image','video'}
# Whatever the pack directory holds, plus 'original'. Adding an effect is
# adding a JSON file; no code change and no list to keep in sync.
_VISUAL_FILTERS={'original'} | {item['id'] for item in _packs.effects()}

def _check_card(v,label):
    if not isinstance(v,dict): raise ValueError(f'{label}设置无效')
    if set(v)-{'path','sha256','seconds','kind'}: raise ValueError(f'{label}设置含未知字段')
    p=v.get('path')
    if not isinstance(p,str) or not p.strip(): raise ValueError(f'{label}需要先选择文件')
    if v.get('kind') not in _CARD_KINDS: raise ValueError(f'{label}类型需为图片或视频')
    sec=v.get('seconds')
    if type(sec) is not int and type(sec) is not float: raise ValueError(f'{label}时长需为数字')
    if not 0.5<=float(sec)<=30: raise ValueError(f'{label}时长需在 0.5–30 秒')
    sha=v.get('sha256')
    if sha is not None and (not isinstance(sha,str) or len(sha)!=64): raise ValueError(f'{label}指纹无效')

def _check_motion(v):
    if not isinstance(v,dict):raise ValueError('动效设置无效')
    if set(v)-{'sticker','flower'}:raise ValueError('动效设置含未知字段')
    for label,row in v.items():
        if not isinstance(row,dict):raise ValueError(f'动效 {label} 设置无效')
        if set(row)-{'preset'}:raise ValueError(f'动效 {label} 设置含未知字段')
        if row.get('preset') not in MOTION_PRESETS:raise ValueError(f'动效 {label} 需为 ' + '/'.join(MOTION_PRESETS))

def _check_cover(v):
    if not isinstance(v,dict): raise ValueError('封面设置无效')
    if set(v)-{'mode','path','sha256','seconds'}: raise ValueError('封面设置含未知字段')
    mode=v.get('mode')
    if mode not in _COVER_MODES: raise ValueError('封面模式需为 auto/frame/file')
    if mode=='file':
        p=v.get('path')
        if not isinstance(p,str) or not p.strip(): raise ValueError('封面需要先选择图片')
        sha=v.get('sha256')
        if sha is not None and (not isinstance(sha,str) or len(sha)!=64): raise ValueError('封面指纹无效')
    if mode=='frame':
        sec=v.get('seconds')
        if type(sec) is not int and type(sec) is not float: raise ValueError('封面需要指定秒数')
        if not 0<=float(sec)<=3600: raise ValueError('封面秒数需在 0–3600 之间')

@dataclass(frozen=True)
class ProductionSettings:
    voice:bool=False;speaker:str='Serena';voice_engine:str='vox';vox_voice:str='natural_female';doubao_voice:str='zh_female_vv_uranus_bigtts';subtitles:bool=True;subtitle_size:int=54;subtitle_bottom:int=380;subtitle_border:int=3;subtitle_style:str='classic';highlight_source:str='ai';subtitle_highlight:bool=True;sticker_enabled:bool=True;sfx_enabled:bool=True;flower_enabled:bool=True;flower_style:str='auto';flower_density:str='high';bgm:bool=False;bgm_path:str='';bgm_volume:float=0.20;dedup:str='off';beauty:bool=False;beauty_strength:float=0.25;visual_filter:str='original';visual_filter_strength:float=0.35;speed:float=1.0;sentence_gap_seconds:Optional[float]=None;target_seconds:int=0;shot_reuse:int=1;cover:Optional[dict]=None;intro:Optional[dict]=None;outro:Optional[dict]=None;width:int=1080;height:int=1920;fps:int=30;codec:str='h264';logo_enabled:bool=False;logo_path:str='';logo_sha256:str='';logo_pos:str='tr';logo_scale:float=0.16;logo_opacity:float=0.9;watermark_enabled:bool=False;watermark_text:str='';watermark_pos:str='br';watermark_size:int=36;watermark_opacity:float=0.6;voice_volume:float=1.0;pronunciations:Optional[list]=None;subtitle_overrides:Optional[list]=None;overlay_enabled:bool=False;overlay_images:Optional[list]=None;motion:Optional[dict]=None;beat_sync:bool=False;factory_remotion_enabled:bool=False;factory_style:str='editorial';factory_accent:str='champagne_gold';factory_cover_3x4:bool=False;factory_ducking_enabled:bool=False;factory_score_enabled:bool=False;factory_auto_random:bool=False;factory_brand_tag:str='';factory_title:str='';factory_output_dir:str='';factory_ducking_floor:float=0.28;factory_transition_frames:int=8;factory_concurrency:int=4;factory_trim_silence:bool=False;factory_smart_shots:bool=False;factory_template:str='sentence';factory_jianying_draft:bool=False
    @classmethod
    def from_dict(cls,d):
        if set(d)-set(cls.__dataclass_fields__):raise ValueError('unknown production setting')
        data=dict(d)
        if 'pronunciations' in data:data['pronunciations']=normalize_rules(data['pronunciations'])
        # Qwen 配音环境已下线（本机只保留 Vox），历史设置里的 qwen 一律迁移到 vox，
        # 否则老产品出片会走到一个已经不存在的配音环境上。
        if data.get('voice_engine')=='qwen':data['voice_engine']='vox'
        x=cls(**data);x.validate();return x
    def validate(self):
        for k in ('voice','subtitles','bgm','beauty'):
            if type(getattr(self,k)) is not bool:raise ValueError(f'{k} must be boolean')
        if not isinstance(self.speaker,str) or self.speaker not in _SPEAKERS:raise ValueError('speaker 不在支持列表')
        if not isinstance(self.voice_engine,str) or self.voice_engine not in _VOICE_ENGINES:raise ValueError('voice_engine must be vox or doubao')
        if not isinstance(self.vox_voice,str) or not (self.vox_voice in _VOX_VOICES or is_clone_voice_id(self.vox_voice)):raise ValueError('vox_voice must be a built-in preset or a clone folder name')
        if not isinstance(self.doubao_voice,str) or not _DOUBAO_VOICE_RE.match(self.doubao_voice.strip()):raise ValueError('doubao_voice must be a Doubao speaker id')
        if self.bgm and (not self.bgm_path or not Path(self.bgm_path).is_file()):raise ValueError('BGM 文件不存在')
        if self.dedup not in _DEDUP:raise ValueError('dedup must be off/light/double')
        if self.visual_filter not in _VISUAL_FILTERS:raise ValueError('visual_filter 需为 original 或效果包之一：'+','.join(sorted(_VISUAL_FILTERS)))
        for k in ('beauty_strength','visual_filter_strength'):
            v=getattr(self,k)
            if type(v) not in (int,float) or not 0<=float(v)<=1:raise ValueError(f'{k}范围需为 0–1')
        if (self.width,self.height) not in ((1080,1920),(1920,1080)) or self.fps!=30 or self.codec!='h264':raise ValueError('输出规格需为 1080x1920 或 1920x1080 / 30fps / H264')
        if type(self.subtitle_size) is not int or not 24<=self.subtitle_size<=100:raise ValueError('subtitle_size 24..100')
        if type(self.subtitle_bottom) is not int or not 100<=self.subtitle_bottom<=800:raise ValueError('subtitle_bottom 100..800')
        if type(self.subtitle_border) is not int or not 0<=self.subtitle_border<=8:raise ValueError('subtitle_border 0..8')
        if self.subtitle_style not in SUBTITLE_STYLES:raise ValueError('subtitle_style must be legacy/classic/neon/peach/mint/orange/minimal')
        if self.flower_style!='auto' and self.flower_style not in FLOWER_STYLES:raise ValueError('flower_style must be auto or a known flower style')
        if self.flower_density not in ('low','normal','high','max'):raise ValueError('flower_density must be low/normal/high/max')
        if self.highlight_source not in ('ai','rules','manual'):raise ValueError('highlight_source must be ai/rules/manual')
        for k in ('subtitle_highlight','sticker_enabled','sfx_enabled','flower_enabled'):
            if type(getattr(self,k)) is not bool:raise ValueError(f'{k} must be boolean')
        if type(self.bgm_volume) not in (int,float) or not 0<=self.bgm_volume<=1:raise ValueError('BGM 音量范围 0..1')
        if type(self.speed) not in (int,float):raise ValueError('speed must be numeric')
        if not 0.85-1e-9<=float(self.speed)<=1.5+1e-9:raise ValueError('语速需在 0.85–1.5 之间')
        gap=self.sentence_gap_seconds
        if gap is not None:
            if type(gap) not in (int,float) or not math.isfinite(float(gap)) or not 0.10-1e-9<=float(gap)<=1.00+1e-9:
                raise ValueError('句间停顿需为 0.10–1.00 秒的有限数字')
        if type(self.target_seconds) is not int or not 0<=self.target_seconds<=3600:raise ValueError('目标时长需为 0–3600 秒的整数（0 表示不设）')
        if type(self.shot_reuse) is not int or self.shot_reuse not in (0,1,2,3):raise ValueError('镜头重复上限需为 0/1/2/3（0 表示不限）')
        for k in ('logo_enabled','watermark_enabled'):
            if type(getattr(self,k)) is not bool:raise ValueError(f'{k} must be boolean')
        if self.logo_enabled:
            if not isinstance(self.logo_path,str) or not self.logo_path or not Path(self.logo_path).is_file():raise ValueError('Logo 图片不存在')
            if Path(self.logo_path).suffix.lower() not in ('.png','.jpg','.jpeg','.webp'):raise ValueError('Logo 需为 PNG/JPG/WebP')
        if self.logo_sha256 and (not isinstance(self.logo_sha256,str) or len(self.logo_sha256)!=64):raise ValueError('Logo 指纹无效')
        if self.logo_pos not in ('tl','tr','bl','br'):raise ValueError('Logo 位置需为 tl/tr/bl/br')
        for k in ('logo_scale','logo_opacity'):
            v=getattr(self,k)
            if type(v) not in (int,float) or not 0<=float(v)<=1:raise ValueError(f'{k}范围需为 0–1')
        if not 0.05<=float(self.logo_scale)<=0.40:raise ValueError('Logo 大小需在 5%–40%')
        if not isinstance(self.watermark_text,str) or len(self.watermark_text)>40 or any(ord(c)<32 for c in self.watermark_text):raise ValueError('水印文字最多 40 字且不能含控制字符')
        if self.watermark_enabled and not self.watermark_text.strip():raise ValueError('启用水印时需填写文字')
        if self.watermark_pos not in ('tl','tr','bl','br'):raise ValueError('水印位置需为 tl/tr/bl/br')
        if type(self.watermark_size) is not int or not 18<=self.watermark_size<=96:raise ValueError('水印字号需在 18–96')
        if type(self.watermark_opacity) not in (int,float) or not 0<=float(self.watermark_opacity)<=1:raise ValueError('水印透明度需在 0–1')
        if type(self.voice_volume) not in (int,float) or not 0<=float(self.voice_volume)<=1:raise ValueError('配音音量需在 0–1')
        normalize_rules(self.pronunciations)
        if self.subtitle_overrides is not None:
            if not isinstance(self.subtitle_overrides,list) or len(self.subtitle_overrides)>500:raise ValueError('逐句字幕最多 500 行')
            for row in self.subtitle_overrides:
                if not isinstance(row,str) or len(row)>200 or any(ord(c)<32 and c not in '\n\t' for c in row):raise ValueError('逐句字幕必须是 200 字以内的文字')
        if type(self.overlay_enabled) is not bool:raise ValueError('overlay_enabled must be boolean')
        if self.overlay_images is not None:
            if not isinstance(self.overlay_images,list) or len(self.overlay_images)>20:raise ValueError('叠加图片最多 20 张')
            for row in self.overlay_images:
                if not isinstance(row,dict) or set(row)-{'path','sha256','name','pos','scale','opacity'}:raise ValueError('叠加图片设置含未知字段')
                path=row.get('path')
                if not isinstance(path,str) or not Path(path).is_file():raise ValueError('叠加图片不存在')
                if Path(path).suffix.lower() not in ('.png','.jpg','.jpeg','.webp'):raise ValueError('叠加图片需为 PNG/JPG/WebP')
                if row.get('pos') not in ('tl','tr','bl','br'):raise ValueError('叠加图片位置需为 tl/tr/bl/br')
                for k in ('scale','opacity'):
                    v=row.get(k)
                    if type(v) not in (int,float) or not 0<=float(v)<=1:raise ValueError(f'叠加图片 {k} 范围需为 0–1')
                if not 0.05<=float(row['scale'])<=0.40:raise ValueError('叠加图片大小需在 5%–40%')
                sha=row.get('sha256')
                if sha and (not isinstance(sha,str) or len(sha)!=64):raise ValueError('叠加图片指纹无效')
        if self.motion is not None:_check_motion(self.motion)
        if self.cover is not None:_check_cover(self.cover)
        if self.intro is not None:_check_card(self.intro,'片头')
        if self.outro is not None:_check_card(self.outro,'片尾')
        for k in ('factory_remotion_enabled','factory_cover_3x4','factory_ducking_enabled','factory_score_enabled','factory_auto_random','factory_trim_silence','factory_smart_shots','factory_jianying_draft'):
            if type(getattr(self,k)) is not bool:raise ValueError(f'{k} must be boolean')
        if self.factory_template not in ('sentence','fusion'):raise ValueError('factory_template 需为 sentence 或 fusion')
        if self.factory_style!='auto' and self.factory_style not in _FACTORY_STYLES:raise ValueError('factory_style 需为 auto 或 '+','.join(sorted(_FACTORY_STYLES)))
        if self.factory_accent!='auto' and self.factory_accent not in _FACTORY_ACCENTS:raise ValueError('factory_accent 需为 auto 或 '+','.join(sorted(_FACTORY_ACCENTS)))
        for k in ('factory_brand_tag','factory_title','factory_output_dir'):
            v=getattr(self,k)
            if not isinstance(v,str) or len(v)>260 or any(ord(c)<32 for c in v):raise ValueError(f'{k} 字符串无效')
        if type(self.factory_ducking_floor) not in (int,float) or not 0.05<=float(self.factory_ducking_floor)<=0.90:raise ValueError('BGM 闪避底音量需在 0.05–0.90')
        if type(self.factory_transition_frames) is not int or not 0<=self.factory_transition_frames<=18:raise ValueError('转场帧数需为 0–18 的整数')
        if type(self.factory_concurrency) is not int or not 1<=self.factory_concurrency<=8:raise ValueError('渲染并发数需为 1–8 的整数')
        return self
    def snapshot(self):return asdict(self)
