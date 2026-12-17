"""Explicit consumer-electronics scope; primary product wins over compatibility text."""
import re

RULES={'tablet':(15,30),'phone':(15,50),'headset':(25,15),'smartwatch':(20,30),
       'tv':(20,50),'camera':(15,40),'speaker':(25,20),'ereader':(20,20),
       'smart_home':(30,10),'console':(10,30),'controller':(10,30),
       'charger':(30,8),'printer':(20,30)}
PATTERNS=[
 ('smart_home',r'\b(?:amazon echo|echo (?:dot|show|pop|studio)|smart (?:plug|bulb|switch|lock|thermostat)|video doorbell|security camera|ring doorbell|blink camera|nest (?:cam|hub|thermostat)|homepod|fire tv stick|chromecast)\b'),
 ('tablet',r'\b(?:ipad|tablets?|galaxy tab|fire (?:hd|max)|lenovo tab|surface pro \d+)\b'),
 ('phone',r'\b(?:iphone|smartphones?|cell phones?|galaxy s\d+|galaxy z (?:fold|flip)|oneplus \d+|motorola (?:edge|razr|moto))\b'),
 ('headset',r'\b(?:airpods|earbuds?|earphones?|headphones?|headsets?|galaxy buds|sony wh-?1000|bose quietcomfort)\b'),
 ('smartwatch',r'\b(?:smartwatch(?:es)?|smart watch(?:es)?|apple watch|galaxy watch|pixel watch|fitbit|garmin (?:venu|forerunner|fenix|vivoactive)|fitness tracker)\b'),
 ('tv',r'\b(?:televisions?|smart tv|oled tv|qled tv|roku tv|fire tv|bravia|projectors?|google tv|roku tv)\b|\b\d{2,3}(?:[ -]inch|["″])[^\n]{0,80}\b(?:tv|oled|qled)\b'),
 ('camera',r'\b(?:digital camera|mirrorless|dslr|action cam(?:era)?|gopro|insta360|drones?|dji (?:mini|air|mavic|osmo)|canon eos|sony alpha|nikon z\d+)\b'),
 ('speaker',r'\b(?:speakers?|soundbars?|sound bars?|jbl flip|jbl charge|sonos)\b'),
 ('ereader',r'\b(?:kindle|e-?readers?|kobo (?:libra|clara|sage))\b'),
 ('controller',r'\b(?:gamepad|gaming controller|wireless controller|dualsense|xbox controller|switch pro controller)\b'),
 ('console',r'\b(?:game console|gaming console|playstation [45]|ps5|xbox series [xs]|nintendo switch)\b'),
 ('charger',r'\b(?:chargers?|power banks?|powerbanks?|charging stations?|charging cables?|usb[- ]?c cables?|lightning cables?|hdmi cables?|usb cables?)\b'),
 ('printer',r'\b(?:3d printers?|printers?|bambu lab (?:a1|p1|x1)|creality (?:ender|k1)|flashforge adventurer)\b')]
RX=[(c,re.compile(p,re.I)) for c,p in PATTERNS]
# An audio device or microphone sold with its own (charging) case is still that device.
INCLUDED_CASE=re.compile(r'\b(?:airpods|earbuds?|headphones?|headsets?|microphones?|lavalier)\b[^\n]{0,80}(?:\bwith\b|\bw/|\+|\band\b)[^\n]{0,40}\bcase\b',re.I)
# Video games name a console only as platform; console hardware says so explicitly.
GAME=re.compile(r'\b(?:edition|digital download|digital code|game[- ]key|physical\]?|remaster(?:ed)?|collection|trilogy|vol\.?\s*\d)\b|\((?:ps[45]|xbox[^)]*|nintendo switch[^)]*|switch[^)]*)\)|\s-\s(?:playstation 5|ps5|nintendo switch|xbox series)[^$\n]{0,40}(?:-|\$|$)',re.I)
CONSOLE_HW=re.compile(r'\bconsoles?\b|\b(?:ps5|playstation 5)\s+(?:pro|slim|digital edition)\b|\bjoy-?cons?\b',re.I)
# Power tools and appliances bundle a charger; it is not the primary product.
TOOL=re.compile(r'\b(?:drill|driver|saw|shovel|blower|vacuum|wrench|ratchet|sander|grinder|trimmer|mower|fan kit|clamp fan|jump starter|batteries)\b',re.I)
DEVICES=re.compile(r'\b(?:ipad|tablet|laptop|notebook|macbook|phone|iphone|smartphone|tv|television)\b',re.I)
NON_SCOPE=re.compile(r'^(?:\[[^\]]+\]\s*)?(?:\d+[ -]?(?:pack|count|oz|lb)\s+)?(?:coffee|food|grocery|shirt|shoes|jacket|mattress|sofa|perfume|fragrance|vitamins|dog food|vacuum)\b',re.I)


def classify(text):
    if NON_SCOPE.search(text) or re.search(r'\b(?:shirt|shoes|clothing|fragrance|grocery|dog food)\b',text,re.I):return 'other'
    primary=re.split(r'\b(?:compatible with|designed for|for use with|for)\b',text,maxsplit=1,flags=re.I)[0]
    if re.search(r'\b(?:case|cover|protector|replacement band|watch band|watch strap|filament|toner|cartridge)\b',primary,re.I):
        if not re.search(r'\b(?:pc|computer)\s+case\b|\b(?:mid|full|super|micro|mini)[\s‐‑–—-]*tower\b',primary,re.I) and not INCLUDED_CASE.search(primary):
            if not re.search(r'\b(?:headphones?|headsets?|earbuds?)\b.*\bwith\b.*\bcase\b',primary,re.I):return 'other'
    matches=[(m.start(),i,cat) for i,(cat,rx) in enumerate(RX) if (m:=rx.search(primary))]
    if not matches:return None
    first=min(matches)
    hardware=re.search(r'\b(?:gaming pc|gaming desktop|desktop computer|motherboard|graphics card|cpu cooler|power supply|pc case|laptop|notebook|macbook)\b',primary,re.I)
    if hardware and hardware.start()<first[0] and first[2]!='charger':return None
    if re.search(r'\b(?:screen protector|filament|toner|cartridge)\b',primary,re.I):return 'other'
    if re.search(r'\bcharging case\b',primary,re.I) and not INCLUDED_CASE.search(primary):return 'other'
    if first[2]=='tv' and re.search(r'\bmonitors?\b',primary,re.I) and not re.search(r'\b(?:televisions?|smart tv|google tv|roku tv|fire tv|projectors?)\b',primary,re.I):return None
    if first[2]=='console' and GAME.search(primary) and not CONSOLE_HW.search(primary):return 'other'
    if first[2]=='charger' and TOOL.search(primary[:first[0]]):return 'other'
    # Pixel phone's dedicated existing category retains its eligibility policy.
    if re.search(r'\bpixel\s+\d',primary,re.I):return None
    return min(matches)[2]
