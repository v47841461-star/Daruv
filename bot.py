import zlib, base64
from bp1 import PART as P1
from bp2 import PART as P2
from bp3 import PART as P3
from bp4 import PART as P4
from bp5 import PART as P5
from bp6 import PART as P6
from bp7 import PART as P7
from bp8 import PART as P8
from bp9 import PART as P9
from bp10 import PART as P10
from bp11 import PART as P11
from bp12 import PART as P12
exec(zlib.decompress(base64.b64decode(P1+P2+P3+P4+P5+P6+P7+P8+P9+P10+P11+P12)), globals())
