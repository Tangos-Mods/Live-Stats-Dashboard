-- Copyright (c) 2026 Pankraz01 (Tango_CGN). GPL-3.0, see LICENSE.txt. Source: https://github.com/Tangos-Mods/Live-Stats-Dashboard
if DBF == nil then
  local function try(f) local ok, v = pcall(f) if ok then return v end return nil end
  local function add(t, k, v) t[k] = (t[k] or 0) + v end

  local houses = table.pack()
  for house, pop, list in string.gmatch("3087:1499:2088=0.01785,2136=0.01388,2137=-0.016185,2141=0.01785,2142=0.01666,2154=0.01428/71188;3141:1496:2088=0.01376,2136=0.01136,2141=0.01376,2142=0.01303,2154=0.01154/71188,2137=0.016185,2139=0.0087,2138=-0.015385,2144=0.006504,2143=0.01425,31700=0.012,2149=0.007353,145220=-0.004285;3142:1497:2088=0.0112,2136=0.00962,2141=0.01119,2142=0.01072,2154=0.00968/71188,2137=0.013725,2139=0.00714,2144=0.005343,2143=0.01151,31700=0.00994,2149=0.006215,2138=0.012902,2153=0.005725,151680=0.0112,31768=-0.00519,2145=0.01,2156=0.005669,151694=0.0061,2150=0.005001,2151=0.004922,2075=-0.00515,145220=0.003529/145223,151702=0.004023;3145:1498:2088=0.00943,2136=0.00833,2141=0.009433,2142=0.00909,2154=0.00833/71188,2137=0.011907,2139=0.00606,2144=0.004535,2143=0.00966,31700=0.00848,2149=0.005375,2138=0.01111,2153=0.004808,151680=0.00944,31768=-0.004425,2145=0.0085,2156=0.004768,151694=0.00529,2150=0.004288,2151=0.004228,2075=-0.004395,145220=0.003/145223,151702=0.003545,2140=0.007528,2155=0.006012,151691=0.005594,2146=0.0054645,2161=0.008658,151698=0.004162,31708=-0.005495,2147=0.0043745,2162=0.004474,151703=0.005102,2166=0.006814,2163=0.004596,145221=0.005333/145225,151701=0.00373;6475:1503:2097=0.0158,2108=0.013756,2159=0.006601,2141=0.01376,2139=0.0087/71187,2137=0.016185,8405=0.0105,2156=0.006543,2143=0.01425,31700=0.012,2149=0.00893,145220=0.003529/145224,151702=0.004641;6514:1504:2097=0.0132,2108=0.0112,2159=0.00542,2141=0.01119,2139=0.00606/71187,2137=0.013725,8405=0.0089,2156=0.00537,2143=0.01151,31700=0.00994,2149=0.0073,145220=0.003/145224,151702=0.004022,2155=0.00669,2138=0.012902,151692=0.005083,31708=0.00637,2145=0.01,151697=0.00643,2162=0.00468,2151=0.005303,2147=-0.0043745;6414:1500:2097=0.02,2108=0.01785,2159=0.00847,2141=0.01785,2139=0.01111/71187;6471:1501:2097=0.0158,2108=0.013756,2159=0.006601,2141=0.01376,2139=0.0087/71187,2153=0.00635,2154=0.01153,2158=0.00905,2157=0.00909,151694=0.00719,55954=0.006,31706=0.00695,151699=0.00615;6472:1502:2097=0.0132,2108=0.0112,2159=0.00542,2141=0.01119,2139=0.00606/71187,2153=0.005245,2154=0.00968,2158=0.00738,2157=0.007405,151694=0.0061,55954=0.005,31706=0.0059,151699=0.005333,31768=0.00519,2138=0.012902,151690=0.007033,2161=0.008745,31707=0.00532,2146=-0.0054645,2163=0.005102,2151=0.005303,145221=0.005333/145226;149684:149681:151680=0.01785,2136=0.01388,151693=0.00925333,2141=0.01785;150584:150510:151680=0.01376,2136=0.01136,151693=0.00757333,2141=0.01376,151689=0.00644,2154=0.01154,151695=0.00662,151694=0.00719,151699=0.00615,151700=0.0065,55954=0.006,145220=0.003529/151753;150585:150511:151680=0.0112,2136=0.00962,151693=0.00641333,2141=0.01119,151689=0.0053,2154=0.00968,151695=0.005685,151694=0.0061,151699=0.005333,151700=0.0056,55954=0.006,145220=0.003529/151753,151691=0.006503,151690=0.007035,151696=0.006166,151697=0.00643,2161=0.008745,151701=0.004261,2151=0.005303,2162=0.005259;150586:150534:151680=0.01376,2136=0.01136,151693=0.00757333,2141=0.01376,2137=0.016185,2153=0.00679,2144=0.00644,2143=0.01425,2156=0.006545,151702=0.004642,2149=0.008475;150587:150542:151680=0.0112,2136=0.00962,151693=0.00641333,2141=0.01119,2137=0.013725,2153=0.005535,2144=0.0053,2143=0.01151,2156=0.00537,151702=0.004022,2149=0.00699,151692=0.005083,2138=0.01356,2155=0.00669,2146=0.006536,151698=0.004833,31708=0.00637,151703=0.005848,2147=0.005121,145221=0.005333/151737", "(%d+):(%d+):([^;]+)") do
    local h = table.pack()
    h.pop = tonumber(pop)
    h.rates = table.pack()
    h.locks = table.pack()
    for p, r, need in string.gmatch(list, "(%d+)=([%d.-]+)/?(%d*)") do
      h.rates[tonumber(p)] = tonumber(r)
      h.locks[tonumber(p)] = tonumber(need)
    end
    houses[tonumber(house)] = h
  end
  local factors = table.pack(1, 1.25, 1.5, 1.75)
  local burners = table.pack()
  for g in string.gmatch("31756,3074,3070,31755,3174,3192,3199,3202,3091,3203,3170,13808,5475,5969,5472,5960,5959,5605,55962,5615,5947,5954,55945,31772,5470,5570,31767,5606,152332,152359,152730,152731,152333,152353,152358,152383,152686,152795,152797,152793,152794", "%d+") do burners[tonumber(g)] = true end
  local services = table.pack()
  for g in string.gmatch("2671,2677,2679,2680,2683,31757,2684,2678,30724,2681,2685,2686,6706,16201,6710,37133,37132,16200,16202,30733,6709,6707,6708,55955,55956,152719,151674,151675,151676,151677,155933", "%d+") do services[tonumber(g)] = true end
  local events = table.pack()
  for g, v in string.gmatch("23870=100,24200=50,24207=50,24161=100,30988=100,30989=100,87503=100,87504=50,87505=50,95030=100,30811=25,144989=100,145098=75,144996=100,145114=100,179435=100", "(%d+)=(%d+)") do events[tonumber(g)] = 1 - tonumber(v) / 100 end
  local cache = table.pack()

  -- full rate including boosts, but without what an incident takes away for a while: illness, unrest, fire, danger nearby
  local function percent(e) return (try(function() return tonumber((string.match(e.ProductivityIncrease, "%d+"))) end) or 0) / 100 end
  local function boost(f)
    local up, part, rest = 1 + (try(function() return f.ProductivityUpgrade end) or 0), 1, 1
    for _, e in pairs(try(function() return f:GetProductivityUpgradeList(true) end) or table.pack()) do
      local left = try(function() return events[e.Guid] end)
      if left then part = part * left else rest = rest * (1 - percent(e)) end
    end
    if part > 0 then return up / part end
    -- nothing is left of the boosts, so add them up the way the game's own tooltip lists them; lasting losses stay in
    up = 1 + (try(function() return f.BoostedModuleProductivity end) or 0)
    for _, e in pairs(try(function() return f:GetProductivityUpgradeList(false) end) or table.pack()) do up = up + percent(e) end
    return up * rest
  end

  -- missing trees or fields stay missing until the player adds some, so they lower what is possible
  local function land(f)
    local part = 1
    for _, k in ipairs(table.pack("FreeAreaProductivityFactor", "FarmfieldProductivityFactor")) do
      local v = try(function() return f[k] end)
      if v and v > 0 and v < 1 then part = part * v end
    end
    return part
  end

  -- factories: only those of the area, count: houses per type; both are looked up if they are not given
  DBC = function(area, factories, count)
    local id = tostring(area.ID)
    local c = table.pack()
    for _, k in ipairs(table.pack("gen", "genMax", "con", "conMax", "flow")) do c[k] = table.pack() end
    local owner = Participants.GetCurrentParticipantGUID

    for _, o in pairs(factories or Scripts:GetObjectGroupByProperty(Properties.Factory7, owner)) do
      pcall(function()
        if o.IsBlueprint or not (factories or tostring(o.Area.ID) == id) then return end
        if try(function() return o.Pausable.IsPausedByRuin end) == true then return end
        local f = o.Factory
        local base = 60000 / f.CycleTime
        local cur, avg, max = base * f.CurrentProductivity, base * f.Productivity, 0
        -- "possible" is the full rate including boosts, also for paused, understaffed or ill buildings
        max = base * boost(f) * land(f)
        if f.RelativeCycleTime > 0 then max = math.max(max, 60000 / f.RelativeCycleTime) end
        if try(function() return o.Pausable.IsPaused end) == true then cur = 0 avg = 0 end
        for _, p in pairs(Static.Factory.GetOutputs(o.GUID)) do
          local k, n = p.Product.Guid, p.Amount
          add(c.gen, k, cur * n) add(c.genMax, k, max * n) add(c.flow, k, avg * n)
        end
        for _, p in pairs(f.Inputs) do
          local k, n = p.Product.Guid, p.Amount
          add(c.con, k, cur * n) add(c.conMax, k, max * n) add(c.flow, k, -avg * n)
        end
        local fuel = burners[o.GUID] and try(function() return f.FuelDurationPerTon end) or 0
        if fuel > 0 then
          -- coal burns by time, not by output: compare with the rate that is possible right now, incidents included
          local burn, rate = 60000 / fuel, base * (1 + (try(function() return f.ProductivityUpgrade end) or 0))
          add(c.conMax, 2085, burn)
          if rate > 0 then add(c.con, 2085, burn * math.min(1, cur / rate)) add(c.flow, 2085, -burn * math.min(1, avg / rate)) end
        end
      end)
    end

    if count == nil then
      count = table.pack()
      for _, o in pairs(Scripts:GetObjectGroupByProperty(Properties.Residence7, owner)) do
        pcall(function()
          if tostring(o.Area.ID) == id and not o.IsBlueprint and not o.Residence.IsAbandoned
            and not (try(function() return o.Health.IsRuinStateActive end) == true) then add(count, o.GUID, 1) end
        end)
      end
    end
    local level = try(function()
      return GameSetup.CurrentGameSetup:GetDifficultyCategoryValue(datasets.DifficultyCategory.NeedConsumption)
    end)
    local factor = factors[(tonumber(level) or 0) + 1] or 1
    for house, n in pairs(count) do
      local h = type(house) == "number" and houses[house]
      if h then
        for p, r in pairs(h.rates) do
          if type(p) == "number" then
            local sat = tonumber(try(function() return area.Economy:GetSatisfaction(h.pop, p) end))
            local need = h.locks[p]
            local off = (need and not (try(function() return Unlock:IsUnlocked(need) end) == true))
              or try(function() return Unlock:IsUnlocked(p) end) == false
              or try(function() return area.Economy:GetIsDistributionPaused(p, h.pop) end) == true
              or (r < 0 and (sat or 0) <= 0)
            if not off then
              local v = n * math.abs(r) * factor
              add(c.con, p, v) add(c.conMax, p, v) add(c.flow, p, -v * math.max(0, math.min(1, sat or 1)))
            end
          end
        end
      end
    end
    return c
  end

  local function num(v)
    local s = string.gsub(string.format("%.1f", v), "%.0$", "")
    local lang = tonumber(try(function() return Language.TextLanguage end)) or 0
    local point = lang == 0 or lang == 5 or lang == 6 or lang == 10 or lang == 11
    if not point then s = string.gsub(s, "%.", ",") end
    return s
  end

  -- mode 1: island of the selected building, mode 2: island in view (build menu),
  -- mode 3: island a ship exchanges goods with; nothing outside the goods transfer window or on the ship's side of it
  -- result: 1 kind (0 nothing, 1 all rows, 2 import only), 2 production, 3 consumption, 4 balance, 5 import, 6 good
  DBF = function(mode, g)
    if services[g] then return table.pack(0, "", "", "", "", g) end
    local area, aboard = nil, false
    if mode == 1 then area = try(function() local a = Selection.Object.Area if a.ID then return a end end) end
    if mode == 3 then
      if not (try(function() return InfoTip:CheckInfoTipSource("TransferGoods") end) == true) then return table.pack(0, "", "", "", "", g) end
      -- the ship's side of the window: its cargo slot is the one under the mouse (or in focus with a gamepad)
      local cargo = try(function() return ui.Scenes.TransferGoods.SceneData.ShipInventoryData.Cargo end)
      aboard = cargo and (cargo.HoveredIndex >= 0 or cargo.FocusedIndex >= 0)
      -- a ship has no island of its own; the window opens next to a trading post, so take the nearest one
      local ship, best = Selection.Object, nil
      for _, a in pairs(Participants.ControlledAreaList) do
        pcall(function()
          local post = Scripts:GetObject(a.KontorID)
          if not (post.SessionGuid == ship.SessionGuid) then return end
          local x, y = post.Position2D.x - ship.Position2D.x, post.Position2D.y - ship.Position2D.y
          local d = x * x + y * y
          if best == nil or d < best then best = d area = a end
        end)
      end
      if area == nil then error("no trading post near the ship") end
    end
    area = area or Area.Current
    if not area.IsOwnedByCurrentParticipant then return table.pack(0, "", "", "", "", g) end
    local id, now = tostring(area.ID), GameClock.PlayTime
    local c = cache[id]
    if c == nil or now < c.time or now - c.time > 3000 then
      c = DBC(area)
      c.time = now
      cache[id] = c
    end

    local gen, con = c.gen[g] or 0, c.con[g] or 0
    local genMax, conMax = math.max(gen, c.genMax[g] or 0), math.max(con, c.conMax[g] or 0)
    -- with a full storage producers stop and the stock cannot show what was delivered
    local full = try(function() return area.Economy:GetStorageAmount(g) >= 0.95 * area.Economy:GetStorageCapacity(g) end) == true

    -- What the stock did beyond production and consumption came in or went out by ship, trade or construction.
    local ship = try(function() return require("qol-stats-tango").rate(id, g) end)
    if ship == nil and not (full and genMax > 0) then
      -- no record yet, for instance just after loading: the game only gives the trend as a whole number
      ship = try(function() return area.Economy:GetStorageTrend(g) - (c.flow[g] or 0) end)
      if ship and math.abs(ship) < 0.75 then ship = 0 end
    end
    local import = "–"
    if ship then
      import = num(ship)
      if math.abs(ship) < 0.05 then import = "0" elseif ship > 0 then import = "+" .. import end
    end

    local bal = gen - con + (ship or 0)
    local text = num(bal)
    if bal >= 0.05 then text = "<font color='#6FCF5F'>+" .. text .. "</font>"
    elseif bal <= -0.05 and not full then text = "<font color='#E05A4A'>" .. text .. "</font>"
    elseif bal > -0.05 then text = "0" end
    local kind = 1
    if genMax + conMax < 0.001 then kind = 2 end
    -- the game refreshes the texts before it hides the rows, so hidden rows keep their texts
    if aboard then kind = 0 end
    return table.pack(kind, num(gen) .. "/" .. num(genMax), num(con) .. "/" .. num(conMax), text, import, g)
  end
end

-- Only reads values and writes them to the game log (lines start with ANNODASH), where the dashboard picks them up.
-- The island in view is written once a second, the others in turn. The work is spread over the ticks (two a second),
-- because going through all buildings of a large game at once would be a visible hitch.
local T = {}
local STEP = 250                    -- buildings looked at per tick to find out which island they belong to
local ROOM = 780                    -- the game cuts log lines after about 1000 characters

local ticks, turn = 0, 0
local lists, houses = {}, {}        -- per island: its factories, its number of houses per type
local scan, scanned = nil, false

local function try(f) local ok, v = pcall(f) if ok then return v end return nil end
local function round(v) return (string.format("%.2f", v):gsub("%.?0+$", "")) end

-- one part of the way through all buildings; the finished lists replace the old ones
local function look()
    local owner = Participants.GetCurrentParticipantGUID
    if scan == nil then
        scan = { at = 1, lists = {}, houses = {}, all = {} }
        for _, o in pairs(Scripts:GetObjectGroupByProperty(Properties.Factory7, owner)) do scan.all[#scan.all + 1] = o end
        scan.factories = #scan.all
        for _, o in pairs(Scripts:GetObjectGroupByProperty(Properties.Residence7, owner)) do scan.all[#scan.all + 1] = o end
    end
    local last = math.min(scan.at + STEP - 1, #scan.all)
    for i = scan.at, last do
        pcall(function()            -- it may have been torn down since
            local o = scan.all[i]
            local id = tostring(o.Area.ID)
            if i <= scan.factories then
                local l = scan.lists[id] or {}
                scan.lists[id] = l
                l[#l + 1] = o
            elseif not o.IsBlueprint and not o.Residence.IsAbandoned and not (try(function() return o.Health.IsRuinStateActive end) == true) then
                local h = scan.houses[id] or {}
                scan.houses[id] = h
                h[o.GUID] = (h[o.GUID] or 0) + 1
            end
        end)
    end
    scan.at = last + 1
    if scan.at > #scan.all then lists, houses, scan, scanned = scan.lists, scan.houses, nil, true end
end

local function send(area, now, current)
    local id = tostring(area.ID)
    -- a line without goods still tells the dashboard which island is in view
    if lists[id] == nil and houses[id] == nil and not (current and scanned) then return end
    local c = DBC(area, lists[id] or {}, houses[id] or {})
    local goods, seen, parts, line = {}, {}, {}, ""
    for _, k in ipairs({ "genMax", "conMax" }) do
        for g, v in pairs(c[k]) do
            if type(g) == "number" and v > 0 and not seen[g] then seen[g] = true goods[#goods + 1] = g end
        end
    end
    table.sort(goods)
    for _, g in ipairs(goods) do
        local gen, con = c.gen[g] or 0, c.con[g] or 0
        local item = g .. ":" .. round(gen) .. ":" .. round(con) .. ":" .. round(math.max(gen, c.genMax[g] or 0)) .. ":" .. round(math.max(con, c.conMax[g] or 0))
            .. ":" .. round(tonumber(try(function() return area.Economy:GetStorageAmount(g) end)) or -1)
            .. ":" .. round(tonumber(try(function() return area.Economy:GetStorageCapacity(g) end)) or -1) .. ";"
        if #line + #item > ROOM then parts[#parts + 1] = line line = "" end
        line = line .. item
    end
    parts[#parts + 1] = line
    local session = tostring(try(function() return Scripts:GetObject(area.KontorID).SessionGuid end) or 0)
    for i, part in ipairs(parts) do
        system.log("ANNODASH 1 " .. id .. " " .. session .. " " .. now .. " " .. (current and 1 or 0) .. " " .. i .. "/" .. #parts
            .. " [" .. tostring(area.CityName) .. "] " .. part)
    end
end

local function step()
    look()
    -- the clock of the savegames; if the game does not hand it out, the dashboard works out the difference to this one
    local now = string.format("%.0f", try(function() return tonumber(tostring(GameClock.CorporationTime)) end)
        or tonumber(tostring(GameClock.PlayTime)))
    local here = try(function()
        local a = Area.Current
        if a.IsOwnedByCurrentParticipant and a.ID then return a end
    end)
    if here and ticks % 2 == 0 then send(here, now, true) return end
    local all = Participants.ControlledAreaList
    if #all == 0 then return end
    turn = turn % #all + 1
    if not (here and tostring(all[turn].ID) == tostring(here.ID)) then send(all[turn], now, false) end
end

function T.Load() ticks, turn, lists, houses, scan, scanned = 0, 0, {}, {}, nil, false end
local failed = 0
function T.Tick()
    ticks = ticks + 1
    if try(function() return GameSession.SessionGUID end) == nil then return end
    local ok, err = pcall(step)
    if not ok and failed < 5 then failed = failed + 1 system.log("ANNODASH error " .. tostring(err)) end
end
return T
