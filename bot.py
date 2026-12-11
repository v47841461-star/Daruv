import zlib, base64
from bot_part1 import PART as P1
from bot_part2 import PART as P2
from bot_part3 import PART as P3
from bot_part4 import PART as P4
from bot_part5 import PART as P5
from bot_part6 import PART as P6
exec(zlib.decompress(base64.b64decode(P1+P2+P3+P4+P5+P6)), globals())
