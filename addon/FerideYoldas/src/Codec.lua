-- Feride Yoldas: piksel koprusu cerceve kodlayicisi.
-- Masaustu tarafi: feride_yoldas/codec.py (ayni sabitler, ayni yerlesim).
--
-- Cerceve = COLS x ROWS hucre (satir satir). Ilk 16 hucre:
--   0-5  : beyaz/siyah sirasi (bulucu)
--   6    : kip isareti (mor = 2 bit/kanal, camgobegi = 1 bit/kanal)
--   7    : siyah
--   8-15 : gri kalibrasyon 0,1,2,3,0,1,2,3 (kanal basina seviye)
-- Sonraki hucreler: baslik (14 bayt) + yuk.
--   Kip 2: hucre basina 6 bit (R,G,B her biri 2 bit, seviye 0..3)
--   Kip 1: hucre basina 3 bit (R,G,B her biri 1 bit)
-- Baslik: 'F', surum, sira, kip, mesajNo(2), parcaNo, parcaSayisi, yukUzunlugu(2), Adler-32(4)
-- Adler-32 = baslik(ilk 10 bayt) + yuk uzerinden.

local FY = FerideYoldas
local Codec = {}
FY.Codec = Codec

local floor = math.floor
local char = string.char
local byte = string.byte

Codec.COLS = 96
Codec.ROWS = 12
Codec.CELLS = Codec.COLS * Codec.ROWS
Codec.SYNC_CELLS = 16
Codec.DATA_CELLS = Codec.CELLS - Codec.SYNC_CELLS
Codec.HEADER_LEN = 14
Codec.MAGIC = 70
Codec.VERSION = 1

-- Bir cercevede tasinabilecek en fazla yuk bayti.
function Codec.Capacity(mode)
    local bitsPerCell = (mode == 1) and 3 or 6
    return floor(Codec.DATA_CELLS * bitsPerCell / 8) - Codec.HEADER_LEN
end

local W, K = { 3, 3, 3 }, { 0, 0, 0 }
local MARK2, MARK1 = { 3, 0, 3 }, { 0, 3, 3 }
local SYNC = {
    [0] = W, K, W, K, W, K, MARK2, K,
    { 0, 0, 0 }, { 1, 1, 1 }, { 2, 2, 2 }, { 3, 3, 3 },
    { 0, 0, 0 }, { 1, 1, 1 }, { 2, 2, 2 }, { 3, 3, 3 },
}

-- k. bulucu/kalibrasyon hucresinin seviyeleri {r,g,b} (0..3).
function Codec.SyncLevels(k, mode)
    if k == 6 then
        return (mode == 1) and MARK1 or MARK2
    end
    return SYNC[k]
end

function Codec.Adler32(s)
    local a, b = 1, 0
    for i = 1, #s do
        a = (a + byte(s, i)) % 65521
        b = (b + a) % 65521
    end
    return b, a
end

local function u16(n)
    n = floor(n) % 65536
    return char(floor(n / 256), n % 256)
end

-- Baslik + yuk baytlarini uretir.
function Codec.BuildFrameBytes(seq, mode, msgId, idx, count, payload)
    payload = payload or ""
    local head = char(Codec.MAGIC, Codec.VERSION, seq % 256, mode)
        .. u16(msgId) .. char(idx % 256, count % 256) .. u16(#payload)
    local hi, lo = Codec.Adler32(head .. payload)
    return head .. u16(hi) .. u16(lo) .. payload
end

-- Baytlari hucre kodlarina cevirir: out[1..n] (kip 2: 0..63, kip 1: 0..7). Donus: n.
function Codec.BytesToCells(bytes, mode, out)
    local pad = (3 - #bytes % 3) % 3
    if pad > 0 then bytes = bytes .. string.rep("\0", pad) end
    local k = 0
    for i = 1, #bytes, 3 do
        local b0, b1, b2 = byte(bytes, i, i + 2)
        local v = b0 * 65536 + b1 * 256 + b2
        if mode == 1 then
            out[k + 1] = floor(v / 2097152) % 8
            out[k + 2] = floor(v / 262144) % 8
            out[k + 3] = floor(v / 32768) % 8
            out[k + 4] = floor(v / 4096) % 8
            out[k + 5] = floor(v / 512) % 8
            out[k + 6] = floor(v / 64) % 8
            out[k + 7] = floor(v / 8) % 8
            out[k + 8] = v % 8
            k = k + 8
        else
            out[k + 1] = floor(v / 262144) % 64
            out[k + 2] = floor(v / 4096) % 64
            out[k + 3] = floor(v / 64) % 64
            out[k + 4] = v % 64
            k = k + 4
        end
    end
    return k
end

-- Hucre kodunu kanal seviyelerine (0..3) cevirir.
function Codec.CodeLevels(code, mode)
    if mode == 1 then
        return floor(code / 4) * 3, (floor(code / 2) % 2) * 3, (code % 2) * 3
    end
    return floor(code / 16), floor(code / 4) % 4, code % 4
end
