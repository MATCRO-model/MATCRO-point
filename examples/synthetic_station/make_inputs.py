"""Regenerate the synthetic station inputs in this folder.

The weather is invented: a smooth seasonal cycle with rain every fourth day.
It exists to show the input format and to check an installation, not to say
anything about any real place. Run: python make_inputs.py
"""
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
YEAR = 2001


def weather(doy):
    season = math.sin(2 * math.pi * (doy - 105) / 365.0)
    tmean = 15.0 + 10.0 * season                      # degC
    return [tmean, tmean + 5.0, tmean - 5.0,
            12.0 if doy % 4 == 0 else 0.5,             # precipitation, mm/day
            15.0 + 8.0 * season,                       # shortwave, MJ m-2 day-1
            0.006 + 0.003 * (season + 1),              # specific humidity, kg/kg
            2.5, 101000.0, 0.0]                        # wind m/s, pressure Pa, ozone ppb


def main():
    rows = ['year,doy,TMP,TMX,TMN,PRC,RSD,SHM,WND,PRS,OZN']
    for doy in range(1, 366):
        rows.append(','.join([str(YEAR), str(doy)] + [repr(round(v, 6)) for v in weather(doy)]))
    (HERE / 'meteo.csv').write_text('\n'.join(rows) + '\n', encoding='utf-8')
    (HERE / 'site.csv').write_text('PLT,HVT,GDDm,SOIL,NFERT,LND,Vsat\n140,300,36000,3,30,1,0\n',
                                   encoding='utf-8')
    (HERE / ('co2_%d.txt' % YEAR)).write_text('400.0\n', encoding='utf-8')
    setting = [
        ('STYR', YEAR), ('ENYR', YEAR), ('STDOY', 1), ('ENDOY', 365),
        ('WEST', '137.75'), ('WERES', '0.5'), ('SOUTH', '35.75'), ('NSRES', '0.5'),
        ('IRR', 0), ('CRP_Name', 'Soybeans'), ('WND_HGT', '10.0'),
        # model value = stored value * MUL + ADD
        ('TMP_ADD', '273.15'), ('TMX_ADD', '273.15'), ('TMN_ADD', '273.15'),
        ('PRC_MUL', repr(1 / 86400.0)), ('RSD_MUL', repr(1e6 / 86400.0))]
    lines = ['%-15s%s' % (key, value) for key, value in setting]
    (HERE / 'setting.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
