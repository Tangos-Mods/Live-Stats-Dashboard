"""The live mod in a mock of the game: what it writes to the log. Needs a lua51.dll: the one of OBS Studio, or LUA_DLL."""
import ctypes, os, unittest
from pathlib import Path

from island import GameLog

MOD = Path(__file__).resolve().parents[2] / "mod/live-stats-dashboard-tango"
DLL = Path(os.environ.get("LUA_DLL", r"C:\Program Files\obs-studio\bin\64bit\lua51.dll"))
GAME = r'''
table.pack = table.pack or function(...) return {n = select("#", ...), ...} end
out = {} system = {log = function(s) out[#out + 1] = s end}
names = {[2085] = {"data/ui/coal.png", "Kohle"}, [2137] = {"data/ui/x.png", "Brot"}, [900201] = {"data/other/pitch.png", "Pech | Teer"}, [900301] = {"", "Pechsiederei"}, [5472] = {"", "Backofen"}}
AssetData = function(g) assert(names[g], "no asset " .. tostring(g)) return {Icon = names[g][1], Text = names[g][2]} end
local function list(t) local r = {} for _, p in ipairs(t) do r[#r + 1] = {Product = {Guid = p[1]}, Amount = p[2]} end return r end
made = {[900301] = list {{900201, 2}}, [5472] = list {{2137, 1}}, [1980117020] = list {{900001, 900009}}, [1980117021] = list {{900301, 1}, {5472, 1}}}
used = {[900301] = list {{2137, 1}}, [5472] = {}, [1980117020] = list {{900101, 2000000}}, [1980117021] = list {{2137, 1}, {900201, 1}}, [1980117022] = {}}
Static = {Factory = {GetOutputs = function(g) return made[g] end, GetInputs = function(g) return used[g] end}}
GetProductFromNeed = function(n) return n == 900101 and 900201 or 0 end
area = {ID = 8644, KontorID = 1, CityName = "Porto", IsOwnedByCurrentParticipant = true, Economy = setmetatable({}, {__index = function(_, k)
  return function() if k == "GetIsDistributionPaused" then return false end return 1 end end})}
factories, homes = {}, {}
for _, g in ipairs({900301, 900301, 5472}) do factories[#factories + 1] = {GUID = g, Area = area, Pausable = {IsPaused = false}, Factory = {CycleTime = 45000,
  CurrentProductivity = 1, Productivity = 1, RelativeCycleTime = 45000, ProductivityUpgrade = 0, FuelDurationPerTon = 120000, Inputs = used[g]}} end
for i = 1, 10 do homes[i] = {GUID = 900001, Area = area, Residence = {IsAbandoned = false}, Health = {IsRuinStateActive = false}} end
Properties = {Factory7 = 1, Residence7 = 2}
Scripts = {GetObjectGroupByProperty = function(_, p) return p == 1 and factories or homes end, GetObject = function() return {SessionGuid = 3245} end}
Participants = {GetCurrentParticipantGUID = 41, ControlledAreaList = {area}} Area = {Current = area}
GameClock = {PlayTime = 1000, CorporationTime = 1000} GameSession = {SessionGUID = 3245}
Unlock = {IsUnlocked = function() return true end} datasets = {DifficultyCategory = {NeedConsumption = 8}}
GameSetup = {CurrentGameSetup = {GetDifficultyCategoryValue = function() return 0 end}}
'''


HEAD = "[Lua: Console] @live-stats-dashboard/live-stats-dashboard.lua(330): "       # the game writes it in front of each line


@unittest.skipUnless(DLL.is_file(), "no lua51.dll")
class LiveMod(unittest.TestCase):
    def setUp(self):
        self.lua = lua = ctypes.CDLL(str(DLL))
        lua.luaL_newstate.restype, lua.lua_tolstring.restype = ctypes.c_void_p, ctypes.c_char_p
        lua.lua_tolstring.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
        lua.luaL_openlibs.argtypes = lua.lua_close.argtypes = [ctypes.c_void_p]
        lua.luaL_loadstring.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        lua.lua_pcall.argtypes = [ctypes.c_void_p] + [ctypes.c_int] * 3
        lua.lua_settop.argtypes = [ctypes.c_void_p, ctypes.c_int]
        self.state = lua.luaL_newstate()
        self.addCleanup(lua.lua_close, self.state)
        lua.luaL_openlibs(self.state)
        self.run_lua(GAME)
        code = (MOD / "live-stats-dashboard/live-stats-dashboard.lua").read_text("utf-8")
        self.run_lua(f"mod = (function() {code}\nend)() mod.Load()")

    def run_lua(self, code):
        failed = self.lua.luaL_loadstring(self.state, code.encode()) or self.lua.lua_pcall(self.state, 0, 1, 0)
        text = (self.lua.lua_tolstring(self.state, -1, None) or b"").decode("utf-8")
        self.lua.lua_settop(self.state, 0)
        if failed:
            raise AssertionError(text)
        return text

    def lines(self, ticks=12):
        self.run_lua(f"out = {{}} for i = 1, {ticks} do mod.Tick() end")
        return [HEAD + line for line in self.run_lua(r'return table.concat(out, "\n")').split("\n")]

    def heard(self, lines):
        log, news = GameLog("."), []
        log.on_news = lambda kind, fields: news.append((kind, *fields))
        for line in lines:
            if m := GameLog.NEWS.search(line.encode()):
                log._news(m[1].decode(), m[2].decode().split("|"))
        return news

    def test_goods_and_workshops_are_described_once(self):
        lines = self.lines()
        self.assertEqual([l for l in lines if "error" in l], [])
        self.assertEqual(sorted(self.heard(lines)), [
            ("F", "5472", "45000", "2137:1", "", "1", "Backofen"), ("F", "900301", "45000", "900201:2", "2137:1", "1", "Pechsiederei"),
            ("G", "2085", "data/ui/coal.png", "Kohle"), ("G", "2137", "data/ui/x.png", "Brot"), ("G", "900201", "data/other/pitch.png", "Pech   Teer")])
        self.assertEqual(self.heard(self.lines()), [])
        self.run_lua("mod.Load()")                          # another savegame, perhaps another log file
        self.assertEqual(len(self.heard(self.lines())), 5)

    def test_goods_nobody_makes_or_uses_are_described_too(self):              # a trader may still sell them
        self.run_lua('for i = 1, 30 do local g = 900400 + i names[g] = {"data/ui/fhd/icon_" .. i .. ".png", "Ware " .. i} table.insert(used[1980117021], {Product = {Guid = g}, Amount = 1}) end '
                     'names[900501], names[900502], names[900503] = {"", "Enkelin"}, {"", "Tochter"}, {"", "Haus"} '
                     'used[1980117022] = {{Product = {Guid = 900501}, Amount = 900502}, {Product = {Guid = 900502}, Amount = 900401}, {Product = {Guid = 900503}, Amount = 900001}}')
        heard = self.heard(self.lines(40))
        self.assertEqual({f[1] for f in heard if f[0] == "G"}, {"2085", "2137", "900201", "900501", "900502"} | {str(900401 + i) for i in range(30)})
        self.assertEqual(len(heard), len({f[1] for f in heard}))                # each of them once
        self.assertEqual(self.heard(self.lines(40)), [])

    def test_planned_buildings_are_not_described(self):
        self.run_lua('for _, g in ipairs({5472, 5473}) do table.insert(factories, 1, {GUID = g, Area = area, IsBlueprint = true, Pausable = {IsPaused = false}, '
                     'Factory = {CycleTime = 0, CurrentProductivity = -1, Productivity = 0, RelativeCycleTime = 0, Inputs = {}}}) end '
                     'names[5473], made[5473], used[5473] = {"", "Plan"}, {}, {}')
        self.assertEqual({(f[1], f[2]) for f in self.heard(self.lines()) if f[0] == "F"}, {("5472", "45000"), ("900301", "45000")})

    def test_workshop_that_no_longer_burns_coal(self):
        self.run_lua("table.remove(made[1980117021])")      # another mod took it away from 5472, so the patch no longer lists it
        lines = self.lines()
        self.assertEqual({f[1]: f[5] for f in self.heard(lines) if f[0] == "F"}, {"5472": "0", "900301": "1"})

    def test_houses_of_other_mods_use_goods(self):
        figures = [m for l in self.lines() if (m := GameLog.FIGURES.search(l.encode()))]
        goods = {g: v for g, *v in (item.split(b":") for item in figures[-1][8].split(b";") if item)}
        self.assertEqual(goods[b"900201"][1], b"0.2")       # ten houses with 0.02 t per minute each
        self.assertEqual(goods[b"2085"][3], b"1.5")         # coal for three workshops, two of them of another mod

    def test_houses_and_workshops_derived_from_others(self):
        self.run_lua('used[1980117022] = {{Product = {Guid = 900002}, Amount = 900001}, {Product = {Guid = 5474}, Amount = 5472}} made[1980117022] = {} '
                     'homes[1].GUID = 900002 factories[3].GUID = 5474 made[5474], used[5474], names[5474] = made[5472], {}, {"", "Backofen 2"}')
        lines = self.lines()
        self.assertEqual({f[1]: f[5] for f in self.heard(lines) if f[0] == "F"}, {"5474": "1", "900301": "1"})
        figures = [m for l in lines if (m := GameLog.FIGURES.search(l.encode()))]
        goods = {g: v for g, *v in (item.split(b":") for item in figures[-1][8].split(b";") if item)}
        self.assertEqual((goods[b"900201"][1], goods[b"2085"][3]), (b"0.2", b"1.5"))    # as before: ten houses, three workshops

    def test_many_descriptions_are_spread_over_short_lines(self):
        self.run_lua('for i = 1, 60 do local g, f = 910000 + i, 920000 + i names[f] = {"", "Werkstatt " .. i} names[g] = {"data/ui/fhd/base/icon_content/production_goods/icon_3d_name_" .. i .. ".png", "Ware mit Namen " .. i} '
                     'made[f] = {{Product = {Guid = g}, Amount = 1}} used[f] = {} factories[#factories + 1] = {GUID = f, Area = area, Pausable = {IsPaused = false}, Factory = '
                     '{CycleTime = 60000, CurrentProductivity = 1, Productivity = 1, RelativeCycleTime = 60000, ProductivityUpgrade = 0, FuelDurationPerTon = 0, Inputs = {}}} end')
        lines = self.lines(80)
        self.assertEqual(len(self.heard(lines)), 125)
        self.assertLess(max(len(l.encode()) for l in lines), 900)       # the game cuts lines after about 1000 characters
