-- nuz-bridge: game-agnostic mGBA 0.10.x scripting bridge.
-- Serves newline-delimited JSON over TCP on 127.0.0.1:8888.
--
-- Request : {"id":1,"cmd":"ping","args":{}}  or  {"id":1,"batch":[{"cmd":..,"args":..},..]}
-- Response: {"id":1,"ok":true,"result":..}   or  {"id":1,"ok":false,"error":"..","index":i}
--
-- Deferred commands (press, advance, run_until) answer when finished. Only one
-- runs at a time; every later request queues in arrival order behind it. A job
-- is never restarted or dropped: another client's request or disconnect (even one
-- that happens while a reply is sent) leaves it running.

if NUZ_BRIDGE_LOADED then
    print("nuz-bridge already loaded")
    return
end
NUZ_BRIDGE_LOADED = true

-- Locate json.lua next to this script (mGBA's cwd is not the repo).
do
    local info = debug and debug.getinfo(1, "S")
    local src = info and info.source or ""
    local dir = src:match("^@(.*)[/\\][^/\\]*$")
    if dir then
        package.path = dir .. "/?.lua;" .. package.path
    end
end
local json = require("json")

local HOST = "127.0.0.1"
-- Port is configurable via NUZ_BRIDGE_PORT; mGBA's Lua may not expose `os`.
local env_port = (os and os.getenv) and tonumber(os.getenv("NUZ_BRIDGE_PORT")) or nil
local PORT = env_port and math.tointeger(env_port) or 8888

local KEY_BIT = {
    A = 0, B = 1, Select = 2, Start = 3,
    Right = 4, Left = 5, Up = 6, Down = 7,
    R = 8, L = 9,
}

local function int(v, name)
    local n = math.tointeger(v)
    if n == nil then error((name or "value") .. " must be an integer") end
    return n
end

local function keys_to_bits(keys)
    local bits = 0
    for _, name in ipairs(keys or {}) do
        local b = KEY_BIT[name]
        if b == nil then error("unknown key: " .. tostring(name)) end
        bits = bits | (1 << b)
    end
    return bits
end

local function to_hex(raw)
    return (raw:gsub(".", function(c) return string.format("%02x", c:byte()) end))
end

local function from_hex(h)
    if type(h) ~= "string" or #h % 2 ~= 0 or h:find("[^0-9a-fA-F]") then
        error("hex must be an even-length hex string")
    end
    return (h:gsub("..", function(x) return string.char(tonumber(x, 16)) end))
end

local function read_watch(w)
    if w.size == 1 then return emu:read8(w.addr)
    elseif w.size == 2 then return emu:read16(w.addr)
    else return emu:read32(w.addr) end
end

-- ---------------------------------------------------------------------------
-- Immediate commands: fn(args) -> result (errors via error()).
-- ---------------------------------------------------------------------------
local SYNC = {}

function SYNC.ping()
    return { frame = emu:currentFrame(), title = emu:getGameTitle(), code = emu:getGameCode() }
end

function SYNC.read_ranges(a)
    local out = {}
    for i, r in ipairs(a.ranges or {}) do
        local addr, len = int(r[1], "addr"), int(r[2], "len")
        if len < 0 or len > 0x10000 then error("len out of range (max 0x10000)") end
        out[i] = to_hex(emu:readRange(addr, len))
    end
    return out
end

function SYNC.write_range(a)
    local addr = int(a.addr, "addr")
    local raw = from_hex(a.hex)
    for i = 1, #raw do emu:write8(addr + i - 1, raw:byte(i)) end
    return true
end

function SYNC.screenshot(a)
    if type(a.path) ~= "string" then error("path required") end
    emu:screenshot(a.path)
    return a.path
end

function SYNC.save_state(a)
    if type(a.path) ~= "string" then error("path required") end
    if not emu:saveStateFile(a.path) then error("saveStateFile failed") end
    return true
end

function SYNC.load_state(a)
    if type(a.path) ~= "string" then error("path required") end
    if not emu:loadStateFile(a.path) then error("loadStateFile failed") end
    return true
end

-- ---------------------------------------------------------------------------
-- Deferred commands: begin(args) -> done, result, op
-- If not done immediately, op.tick() is called once per frame and returns
-- done, result.
-- ---------------------------------------------------------------------------
local DEFERRED = {}

function DEFERRED.press(a)
    local steps = {}
    for _, s in ipairs(a.seq or {}) do
        steps[#steps + 1] = {
            bits = keys_to_bits(s.keys),
            hold = int(s.hold or 1, "hold"),
            release = int(s.release or 1, "release"),
        }
    end
    local si, phase, left = 0, "release", 0
    -- Advance the state machine to the next phase that lasts >= 1 frame,
    -- applying keys as it goes. Returns true when the sequence is finished.
    local function settle()
        while left <= 0 do
            if phase == "hold" then
                emu:setKeys(0)
                phase, left = "release", steps[si].release
            else
                si = si + 1
                if si > #steps then emu:setKeys(0); return true end
                emu:setKeys(steps[si].bits)
                phase, left = "hold", steps[si].hold
            end
        end
        return false
    end
    if settle() then return true, { frame = emu:currentFrame() } end
    return false, nil, {
        tick = function()
            left = left - 1
            if settle() then return true, { frame = emu:currentFrame() } end
            return false
        end,
        cancel = function() emu:setKeys(0) end,
    }
end

function DEFERRED.advance(a)
    local n = int(a.frames, "frames")
    if n <= 0 then return true, { frame = emu:currentFrame() } end
    local target = emu:currentFrame() + n
    local count = 0
    return false, nil, {
        tick = function()
            count = count + 1
            local f = emu:currentFrame()
            if count >= n and f >= target then return true, { frame = f } end
            return false
        end,
    }
end

function DEFERRED.run_until(a)
    local w = a.watch or {}
    local watch = { addr = int(w.addr, "addr"), size = int(w.size or 1, "size"), op = w.op }
    if watch.size ~= 1 and watch.size ~= 2 and watch.size ~= 4 then error("size must be 1, 2 or 4") end
    if watch.op ~= "changed" and watch.op ~= "eq" and watch.op ~= "ne" then
        error("op must be changed, eq or ne")
    end
    local want = watch.op ~= "changed" and int(w.value, "value") or nil
    local max_frames = int(a.max_frames, "max_frames")
    local initial = read_watch(watch)
    local frames = 0
    local function check(v)
        if watch.op == "changed" then return v ~= initial
        elseif watch.op == "eq" then return v == want
        else return v ~= want end
    end
    if check(initial) then return true, { met = true, frames = 0, value = initial } end
    if max_frames <= 0 then return true, { met = false, frames = 0, value = initial } end
    return false, nil, {
        tick = function()
            frames = frames + 1
            local v = read_watch(watch)
            if check(v) then return true, { met = true, frames = frames, value = v } end
            if frames >= max_frames then return true, { met = false, frames = frames, value = v } end
            return false
        end,
    }
end

-- ---------------------------------------------------------------------------
-- Job engine. A job is one request (a single cmd is a batch of one).
-- ---------------------------------------------------------------------------
local clients = {}      -- id -> {sock=, buf=}
local next_client = 0
local queue = {}        -- pending jobs, arrival order
local current           -- job being run (waiting on a deferred op)

local drop_client  -- forward declaration (used by flush)

-- Non-blocking sockets may accept only part of a large reply; keep the rest in
-- client.out and retry from the frame callback until it is all written.
local function flush(client)
    while clients[client.id] and #client.out > 0 do
        local n, err = client.sock:send(client.out)
        if type(n) == "number" and n > 0 then
            client.out = client.out:sub(n + 1)
        elseif n == 0 or err == socket.ERRORS.AGAIN or (type(n) == "number" and n == -socket.ERRORS.AGAIN) then
            return
        else
            drop_client(client)
            return
        end
    end
end

local function send(client, obj)
    if not clients[client.id] then return end
    local ok, line = pcall(json.encode, obj)
    if not ok then
        line = json.encode({ id = obj.id, ok = false, error = "encode failed: " .. tostring(line) })
    end
    client.out = client.out .. line .. "\n"
    flush(client)
end

local function finish(job, ok, payload, index)
    local r = { id = job.id, ok = ok }
    if ok then
        r.result = job.is_batch and job.results or job.results[1]
    else
        r.error = payload
        if job.is_batch then r.index = index end
    end
    send(job.client, r)
end

-- Run job commands until it completes or blocks on a deferred op.
-- Returns true when the job is finished (response sent).
local function run_job(job)
    while job.index <= #job.cmds do
        local c = job.cmds[job.index]
        local args = type(c.args) == "table" and c.args or {}
        local cmd = c.cmd
        if SYNC[cmd] then
            local ok, res = pcall(SYNC[cmd], args)
            if not ok then finish(job, false, tostring(res), job.index - 1); return true end
            job.results[job.index] = res
            job.index = job.index + 1
        elseif DEFERRED[cmd] then
            local ok, done, res, op = pcall(DEFERRED[cmd], args)
            if not ok then finish(job, false, tostring(done), job.index - 1); return true end
            if done then
                job.results[job.index] = res
                job.index = job.index + 1
            else
                job.op = op
                return false
            end
        else
            finish(job, false, "unknown command: " .. tostring(cmd), job.index - 1)
            return true
        end
    end
    finish(job, true)
    return true
end

local function pump()
    while true do
        if not current then
            current = table.remove(queue, 1)
            if not current then return end
        end
        -- In flight: only the frame callback ticks it. Re-running it here would restart its deferred op
        -- (a press would press again).
        if current.op then return end
        -- finish() may fail to send and drop this job's client, whose drop_client pumps the next job into
        -- `current`: clear only this job, never the one that started meanwhile.
        local job = current
        if not run_job(job) then return end
        if current == job then current = nil end
    end
end

drop_client = function(client)
    if not clients[client.id] then return end
    clients[client.id] = nil
    local kept = {}
    for _, j in ipairs(queue) do
        if j.client ~= client then kept[#kept + 1] = j end
    end
    queue = kept
    if current and current.client == client then
        current = nil
        pcall(function() emu:setKeys(0) end)   -- only its own job's keys: another client's press goes on
    end
    print("nuz-bridge client disconnected")
    pump()
end

local function handle_line(client, line)
    local ok, req = pcall(json.decode, line)
    if not ok or type(req) ~= "table" then
        send(client, { ok = false, error = "invalid json" })
        return
    end
    local job = { client = client, id = req.id, index = 1, results = {} }
    if type(req.batch) == "table" then
        job.is_batch = true
        job.cmds = req.batch
    elseif req.cmd ~= nil then
        job.cmds = { req }
    else
        send(client, { id = req.id, ok = false, error = "missing cmd or batch" })
        return
    end
    queue[#queue + 1] = job
    pump()
end

local function on_received(client)
    while clients[client.id] do
        local data, err = client.sock:receive(4096)
        if data then
            client.buf = client.buf .. data
            while true do
                local nl = client.buf:find("\n", 1, true)
                if not nl then break end
                local line = client.buf:sub(1, nl - 1)
                client.buf = client.buf:sub(nl + 1)
                if line:find("%S") then handle_line(client, line) end
                if not clients[client.id] then return end
            end
        else
            if err ~= socket.ERRORS.AGAIN then drop_client(client) end
            return
        end
    end
end

callbacks:add("frame", function()
    for _, cl in pairs(clients) do
        if #cl.out > 0 then flush(cl) end
    end
    if current and current.op then
        local ok, done, res = pcall(current.op.tick)
        if not ok then
            local job = current   -- see pump(): the send may drop the client and start the next job
            finish(job, false, tostring(done), job.index - 1)
            if current == job then current = nil end
        elseif done then
            current.results[current.index] = res
            current.index = current.index + 1
            current.op = nil
        else
            return
        end
        pump()
    end
end)

-- ---------------------------------------------------------------------------
-- Server
-- ---------------------------------------------------------------------------
local server, err = socket.bind(HOST, PORT)
if not server then
    NUZ_BRIDGE_LOADED = nil
    print("nuz-bridge bind failed: " .. tostring(err))
    return
end
local lok, lerr = server:listen()
if lok and lok < 0 then
    NUZ_BRIDGE_LOADED = nil
    print("nuz-bridge bind failed: listen error " .. tostring(lerr or lok))
    return
end

server:add("received", function()
    local sock = server:accept()
    if not sock then return end
    next_client = next_client + 1
    local client = { id = next_client, sock = sock, buf = "", out = "" }
    clients[client.id] = client
    sock:add("received", function() on_received(client) end)
    sock:add("error", function() drop_client(client) end)
    print("nuz-bridge client connected")
end)

print("nuz-bridge listening on " .. HOST .. ":" .. PORT)
