import pytest
import bot

@pytest.mark.parametrize('title,cat',[
 ('128GB Apple iPad Air M4 Chip 11 Wi-Fi Tablet','tablet'),('Samsung Galaxy S26 smartphone','phone'),
 ('Apple AirPods Pro wireless earbuds','headset'),('Apple Watch Series 12','smartwatch'),
 ('65-inch LG OLED TV','tv'),('Epson Projector','tv'),('DJI Mini drone','camera'),
 ('GoPro action camera','camera'),('JBL Bluetooth Speaker','speaker'),('Amazon Kindle e-reader','ereader'),
 ('Amazon Echo Dot smart speaker','smart_home'),('Sony PlayStation 5 console','console'),
 ('Sony DualSense wireless controller','controller'),('Anker USB-C Charger','charger'),
 ('USB-C cable for iPad','charger'),('Bambu Lab A1 3D Printer','printer'),
 ('TP-Link Wi-Fi 6 Router','networking'),('Intel Wi-Fi adapter','networking'),
 ('Laptop with Wi-Fi 6 and DDR5','laptop'),('Google Pixel 10 Pro Unlocked','pixel'),
 ('Coffee 12 pack','other'),('Shirt for gamers','other')])
def test_scope_and_network_device_safety(title,cat):assert bot.classify(title)==cat


def test_initial_thresholds():
    assert bot.RULES['tablet']==(15,30) and bot.RULES['phone']==(15,50)
    assert bot.RULES['controller']==(10,30) and bot.RULES['headset']==(25,15)

@pytest.mark.parametrize('title,cat',[
 ('Case for iPad Air tablet','other'),('Headphones with carrying case','headset'),
 ('Gaming desktop with headphones bundle','prebuilt'),('3D Printer Filament','other'),
 ('iPhone shirt','other')])
def test_non_electronics_and_primary_product(title,cat):assert bot.classify(title)==cat


def test_generic_phone_conditional_price_guard():
    from test_regressions import approved
    deal = approved('Samsung Galaxy S26 smartphone $100 with trade-in')
    assert deal['cat'] == 'phone'
    assert 'conditional_phone_price' in deal['flags']
    plain = approved('Samsung Galaxy S26 smartphone $500 no trade-in required')
    assert 'conditional_phone_price' not in plain['flags']


def test_only_runner_proven_gadget_feeds_enabled():
    import sources
    terms = {'ipad','tablet','airpods','headphones','smartwatch','tv','camera','speaker','kindle','echo'}
    assert terms <= set(sources.SEARCH_TERMS)
    assert not next(s for s in sources.SOURCES if s.id == '9to5toys-steals').enabled
