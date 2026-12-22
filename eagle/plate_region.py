"""Conservative plate profiles. Geometry is a candidate filter, not a trained regional detector."""
import re

PROVINCES='京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼'
CHINA=re.compile(r'['+PROVINCES+r'][A-Z][A-Z0-9]{5,6}')
LATIN=re.compile(r'[A-Z0-9]+')
PROFILES={
    'universal':dict(ratio=(1.3,6.5),length=(4,10),psm=7,language='eng'),
    'north_america':dict(ratio=(1.3,3.4),length=(3,8),psm=7,language='eng'),
    'europe':dict(ratio=(1.5,6.5),length=(4,10),psm=7,language='eng'),
    'china':dict(ratio=(1.4,4.8),length=(7,8),psm=7,language='chi_sim+eng'),
}

def selected():
    # The regional module is supplied by the settings UI/backend integration.
    from .regional import settings
    value=settings()['region']
    return value if value in PROFILES else 'universal'

def normalize(text,region='universal'):
    if not isinstance(text,str) or len(text)>32:return ''
    code=re.sub(r'[ \t\r\n·-]+','',text)
    if any(c not in PROVINCES and not (c.isascii() and c.isalnum()) for c in code):return ''
    code=code.upper()
    if region in ('china','universal') and CHINA.fullmatch(code) and any(c.isdigit() for c in code):
        return code
    if region=='china':return ''
    lo,hi=PROFILES[region]['length']
    if LATIN.fullmatch(code) and lo<=len(code)<=hi and any(c.isdigit() for c in code):return code
    return ''

def library_code(text):
    # Region changes must not invalidate previously enrolled plates.
    return normalize(text,'universal') or normalize(text,'north_america')

def geometry(width,height,region):
    lo,hi=PROFILES[region]['ratio']
    return width>=40 and height>=12 and lo<=width/height<=hi
