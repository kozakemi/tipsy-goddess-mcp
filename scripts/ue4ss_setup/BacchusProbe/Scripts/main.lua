-- BacchusProbe: Ready-to-run RE-UE4SS Lua reflection probe for PUKEY GODDESS SHOT TRICK (UE 5.8)
-- Triggered via file commands in ue4ss/probe_cmd.txt (no desktop clicks needed).
-- Commands: ping | dump_sdk | dump_jmap | dump_objects | probe_all | lua

local BASE_DIR    = "ue4ss"
local CMD_FILE    = BASE_DIR .. "/probe_cmd.txt"
local SCRIPT_FILE = BASE_DIR .. "/probe_script.lua"
local OUT_FILE    = BASE_DIR .. "/probe_out.txt"
local DONE_FILE   = BASE_DIR .. "/probe_done.txt"

local function write_file(path, content)
    local f = io.open(path, "w")
    if f then
        f:write(content)
        f:flush()
        f:close()
    end
end

local function append_line(path, line)
    local f = io.open(path, "a")
    if f then
        f:write(tostring(line) .. "\n")
        f:flush()
        f:close()
    end
end

local function read_file(path)
    local f = io.open(path, "r")
    if not f then return nil end
    local content = f:read("*a")
    f:close()
    return content
end

local function log_out(msg)
    append_line(OUT_FILE, tostring(msg))
end

-- Exact cooked asset paths extracted offline from PUKEY_GODDESS_SHOT_TRICK-Windows.utoc
local TARGET_BLUEPRINTS = {
    -- Core gameplay state abilities (critical player & goddess decision points)
    "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_SelectGlassPlayer.GA_MainGameState_SelectGlassPlayer_C",
    "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_SelectTrickCard.GA_MainGameState_SelectTrickCard_C",
    "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_ChoiseSkillItem.GA_MainGameState_ChoiseSkillItem_C",
    "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_SuggestChangeRules.GA_MainGameState_SuggestChangeRules_C",
    "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_SelectGlassBartender.GA_MainGameState_SelectGlassBartender_C",
    "/Game/Bacchus/Gameplay/Character/Fam/Ability/GA_Fam_SelectGlass.GA_Fam_SelectGlass_C",
    "/Game/Bacchus/Gameplay/Character/Fam/Ability/GA_Fam_WaitPlayerAction.GA_Fam_WaitPlayerAction_C",
    -- Supporting MainGame state abilities
    "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_Start.GA_MainGameState_Start_C",
    "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_DrawCard.GA_MainGameState_DrawCard_C",
    "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_PlayDrinkToBoard.GA_MainGameState_PlayDrinkToBoard_C",
    "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_ShuffleDrinksOnBoard.GA_MainGameState_ShuffleDrinksOnBoard_C",
    "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_SelectedGlassBoth.GA_MainGameState_SelectedGlassBoth_C",
    "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_Cheer.GA_MainGameState_Cheer_C",
    "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_1stCheers.GA_MainGameState_1stCheers_C",
    "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_CoinFlip.GA_MainGameState_CoinFlip_C",
    "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_ReduceAlcohol.GA_MainGameState_ReduceAlcohol_C",
    "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_BustPlayer.GA_MainGameState_BustPlayer_C",
    "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_BustBartender.GA_MainGameState_BustBartender_C",
    "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_BustBoth.GA_MainGameState_BustBoth_C",
    -- Key UI Widgets not always loaded on Title screen
    "/Game/Bacchus/Art/UI/MainGame/WB_MainGame.WB_MainGame_C",
    "/Game/Bacchus/Art/UI/MainGame/FamRule/WB_MainGame_SuggestFamRule.WB_MainGame_SuggestFamRule_C",
    "/Game/Bacchus/Art/UI/MainGame/FamRule/WB_MainGame_CurrentFamRule.WB_MainGame_CurrentFamRule_C",
    "/Game/Bacchus/Art/UI/MainGame/SelectSkillCard/WB_MainGame_SelectSkillCard.WB_MainGame_SelectSkillCard_C",
    "/Game/Bacchus/Art/UI/MainGame/SelectSkillItem/WB_MainGame_SelectSkillItem.WB_MainGame_SelectSkillItem_C",
    "/Game/Bacchus/Art/UI/MainGame/SelectGlass/WB_MainGame_SelectGlassGuide.WB_MainGame_SelectGlassGuide_C",
    "/Game/Bacchus/Art/UI/MainGame/DrawCard/WB_MainGame_DrawCard.WB_MainGame_DrawCard_C",
    "/Game/Bacchus/Art/UI/MainGame/Board/WB_MainGame_Board.WB_MainGame_Board_C",
    "/Game/Bacchus/Art/UI/MainGame/Board/WB_MainGame_Board_Score.WB_MainGame_Board_Score_C",
}

local TARGET_DATA_ASSETS = {
    "/Game/Bacchus/Gameplay/MainGame/DA_MainGameRule.DA_MainGameRule",
    "/Game/Bacchus/Text/DA_LocalizeTextData_Trick.DA_LocalizeTextData_Trick",
    "/Game/Bacchus/Text/DA_LocalizeTextData_FamRule.DA_LocalizeTextData_FamRule",
    "/Game/Bacchus/Text/DA_LocalizeTextData_SoulsSkill.DA_LocalizeTextData_SoulsSkill",
    "/Game/Bacchus/Text/DA_LocalizeTextData_Drink.DA_LocalizeTextData_Drink",
    "/Game/Bacchus/Text/DA_LocalizeTextData_Battle.DA_LocalizeTextData_Battle",
    "/Game/Bacchus/Gameplay/MainGame/SkillItem/DA_SkillItemV2_0001.DA_SkillItemV2_0001",
    "/Game/Bacchus/Gameplay/MainGame/SkillItem/FamSkill/DA_FamSkillItem_0001.DA_FamSkillItem_0001",
    "/Game/Bacchus/Gameplay/MainGame/Soul/DA_Soul_Common_Blessed01.DA_Soul_Common_Blessed01",
    "/Game/Bacchus/Gameplay/MainGame/Drink/DA_Drink_0010.DA_Drink_0010",
}

local function inspect_uclass(cls)
    if not cls or not cls:IsValid() then return end
    local fullName = cls:GetFullName()
    local superName = "<none>"
    pcall(function()
        local sup = cls:GetSuperStruct()
        if sup and sup:IsValid() then superName = sup:GetFullName() end
    end)
    log_out(string.format("\n=== CLASS %s : %s ===", fullName, superName))

    pcall(function()
        cls:ForEachProperty(function(prop)
            local pName = prop:GetFName():ToString()
            local pType = prop:GetClass():GetFName():ToString()
            local offset = -1
            pcall(function() offset = prop:GetOffset_Internal() end)
            log_out(string.format("  [PROP +0x%04X] %s : %s", offset, pName, pType))
        end)
    end)

    pcall(function()
        cls:ForEachFunction(function(fn)
            local fnName = fn:GetFName():ToString()
            local params = {}
            pcall(function()
                fn:ForEachProperty(function(p)
                    local pName = p:GetFName():ToString()
                    local pType = p:GetClass():GetFName():ToString()
                    table.insert(params, pName .. ":" .. pType)
                end)
            end)
            log_out(string.format("  [FUNC] %s(%s)", fnName, table.concat(params, ", ")))
        end)
    end)
end

local function run_probe_all()
    log_out("=== BacchusProbe: probe_all starting ===")

    -- 1. Load & inspect target Blueprints
    local loadedBPs = 0
    for _, path in ipairs(TARGET_BLUEPRINTS) do
        local obj = StaticFindObject(path)
        if not obj or not obj:IsValid() then
            pcall(function() obj = LoadAsset(path) end)
        end
        if obj and obj:IsValid() then
            loadedBPs = loadedBPs + 1
            inspect_uclass(obj)
        else
            log_out("  [MISS] Could not load: " .. path)
        end
    end
    log_out(string.format("\n--- Loaded %d / %d target Blueprints ---", loadedBPs, #TARGET_BLUEPRINTS))

    -- 2. Inspect localization & DataAssets
    log_out("\n=== DATA ASSETS & LOCALIZATION PROBE ===")
    for _, path in ipairs(TARGET_DATA_ASSETS) do
        local da = StaticFindObject(path)
        if not da or not da:IsValid() then
            pcall(function() da = LoadAsset(path) end)
        end
        if da and da:IsValid() then
            log_out("[DA] " .. da:GetFullName())
            if path:find("DA_LocalizeTextData_") then
                pcall(function()
                    local langs = {}
                    da.Languages:ForEach(function(_, elem)
                        table.insert(langs, elem:get():ToString())
                    end)
                    local count = #da.LocalizeTexts
                    log_out(string.format("  Languages=[%s] Entries=%d", table.concat(langs, ", "), count))
                    local limit = math.min(count, 5)
                    for i = 1, limit do
                        local entry = da.LocalizeTexts[i]
                        local key = entry.Key:ToString()
                        local vals = {}
                        entry.Texts:ForEach(function(_, t)
                            table.insert(vals, t:get():ToString())
                        end)
                        log_out(string.format("    [%d] %s => %s", i, key, table.concat(vals, " | ")))
                    end
                end)
            elseif path:find("DA_SkillItemV2_") then
                pcall(function()
                    log_out(string.format("  SkillItemID=%d ItemName='%s' ReqAlc=%d CanSelect=%s ReqUnopened=%s",
                        da.SkillItemID, da.ItemName:ToString(), da.RequiredAlcohol,
                        tostring(da.bCanSelect), tostring(da.bRequiresUnopenedGlass)))
                end)
            elseif path:find("DA_FamSkillItem_") then
                pcall(function()
                    log_out(string.format("  SkillItemID=%d ItemName='%s' ReqFamAlcPct=%d",
                        da.SkillItemID, da.ItemName:ToString(), da.RequiredFamAlcoholPercent))
                end)
            elseif path:find("DA_Soul_") then
                pcall(function()
                    log_out(string.format("  SoulID=%s SoulName='%s' Desc='%s'",
                        da.SoulID:ToString(), da.SoulName:ToString(), da.DescriptionMain:ToString()))
                end)
            elseif path:find("DA_Drink_") then
                pcall(function()
                    log_out(string.format("  DrinkID=%d DrinkName='%s' Alcohol=%d Special=%s",
                        da.DrinkID, da.DrinkName:ToString(), da.Alcohol, tostring(da.bIsSpecial)))
                end)
            end
        else
            log_out("  [MISS DA] " .. path)
        end
    end

    -- 3. Check UBCS_LocalizedTextSubsystem & UBCS_DeveloperSettings_LocalizedText
    log_out("\n=== LOCALIZED TEXT SUBSYSTEM CHECK ===")
    pcall(function()
        local sub = FindFirstOf("BCS_LocalizedTextSubsystem")
        log_out("UBCS_LocalizedTextSubsystem valid=" .. tostring(sub and sub:IsValid()))
        local cfg = StaticFindObject("/Script/Bacchus.Default__BCS_DeveloperSettings_LocalizedText")
        if cfg and cfg:IsValid() then
            log_out("DeveloperSettings_LocalizedText LocalizeTextDataAsset count=" .. tostring(#cfg.LocalizeTextDataAsset))
        end
    end)

    -- 4. Verify UEditableTextBox & UWidgetBlueprintLibrary classes are reachable
    log_out("\n=== UMG CHAT WIDGET CLASS CHECK ===")
    for _, clsPath in ipairs({
        "/Script/UMG.EditableTextBox",
        "/Script/UMG.EditableText",
        "/Script/UMG.CanvasPanel",
        "/Script/UMG.UserWidget",
        "/Script/UMG.Default__WidgetBlueprintLibrary",
        "/Script/UMG.GameViewportSubsystem",
    }) do
        local c = StaticFindObject(clsPath)
        log_out(string.format("  %s => valid=%s", clsPath, tostring(c and c:IsValid())))
    end

    -- 5. Regenerate CXX headers now that all GA_MainGameState_* / GA_Fam_* / WB_MainGame_* are loaded
    log_out("\n=== Calling GenerateSDK() ===")
    local okSdk, errSdk = pcall(function() GenerateSDK() end)
    log_out("GenerateSDK ok=" .. tostring(okSdk) .. " err=" .. tostring(errSdk))
end

print("[BacchusProbe] Loaded! Polling " .. CMD_FILE .. "\n")

local busy = false

LoopAsync(500, function()
    if busy then return false end
    local cmd = read_file(CMD_FILE)
    if not cmd then return false end

    os.remove(CMD_FILE)
    os.remove(DONE_FILE)
    cmd = cmd:gsub("^%s+", ""):gsub("%s+$", "")
    if cmd == "" then return false end

    busy = true
    write_file(OUT_FILE, "[BacchusProbe] Running command: " .. cmd .. "\n")
    print("[BacchusProbe] Running command: " .. cmd .. "\n")

    local function finish(status, err)
        if not status then
            append_line(OUT_FILE, "[ERROR] " .. tostring(err))
            print("[BacchusProbe] ERROR: " .. tostring(err) .. "\n")
        else
            append_line(OUT_FILE, "[OK]")
        end
        write_file(DONE_FILE, status and "OK" or ("ERR: " .. tostring(err)))
        busy = false
    end

    if cmd == "ping" then
        append_line(OUT_FILE, "PONG from BacchusProbe")
        finish(true)
    elseif cmd == "dump_sdk" then
        local ok, err = pcall(function() GenerateSDK() end)
        finish(ok, err)
    elseif cmd == "dump_jmap" then
        local ok, err = pcall(function() DumpJMAP() end)
        finish(ok, err)
    elseif cmd == "dump_objects" then
        local ok, err = pcall(function() DumpAllObjects() end)
        finish(ok, err)
    elseif cmd == "probe_all" then
        ExecuteInGameThread(function()
            local ok, err = pcall(run_probe_all)
            finish(ok, err)
        end)
    elseif cmd == "lua" then
        ExecuteInGameThread(function()
            local ok, err = pcall(function()
                local env = setmetatable({ log = log_out }, { __index = _G })
                local fn, load_err = loadfile(SCRIPT_FILE, "t", env)
                if not fn then error("loadfile failed: " .. tostring(load_err)) end
                fn()
            end)
            finish(ok, err)
        end)
    else
        finish(false, "Unknown command: " .. cmd)
    end

    return false
end)
