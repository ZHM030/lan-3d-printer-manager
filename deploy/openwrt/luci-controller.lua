-- 局域网多3D打印机管理系统 · LuCI「服务」菜单入口
-- 安装位置：/usr/lib/lua/luci/controller/bambu-thermo.lua
module("luci.controller.bambu-thermo", package.seeall)

function index()
    local e = entry({"admin", "services", "bambu-thermo"}, call("act_open"),
        _("局域网多3D打印机管理系统"), 90)
    e.dependent = false
    e.leaf = true
end

function act_open()
    local raw = luci.http.getenv("HTTP_HOST") or ""
    local host = raw:match("^%[([^%]]+)%]") or raw:match("^([^:]+)")
    if not host or host == "" then
        host = "192.168.5.1"
    end
    local port = "8080"
    pcall(function()
        local uci = require "luci.model.uci".cursor()
        port = uci:get("bambu-thermo", "main", "port") or "8080"
    end)
    local authority = raw:find("^%[") and ("[" .. host .. "]") or host
    luci.http.redirect("http://" .. authority .. ":" .. tostring(port) .. "/")
end
