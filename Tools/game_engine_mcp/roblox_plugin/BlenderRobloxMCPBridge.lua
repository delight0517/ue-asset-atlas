-- Open-source compatible Roblox Studio MCP Bridge Plugin
-- Polls Atlas / local MCP Hub on http://127.0.0.1:28860 for Blender/AI commands.

local HttpService = game:GetService("HttpService")
local ChangeHistoryService = game:GetService("ChangeHistoryService")
local Selection = game:GetService("Selection")

local MCP_URL = "http://127.0.0.1:28860"
local toolbar = plugin:CreateToolbar("Blender MCP")
local toggleBtn = toolbar:CreateButton(
	"BlenderMCPToggle",
	"Connect Roblox Studio to Atlas & AI MCP Hub (127.0.0.1:28860)",
	"rbxassetid://4458901886"
)

local active = true
local wasConnected = false
toggleBtn:SetActive(active)

toggleBtn.Click:Connect(function()
	active = not active
	toggleBtn:SetActive(active)
	if not active then
		wasConnected = false
	end
	warn("[BlenderMCP] Bridge " .. (active and "ENABLED" or "DISABLED"))
end)

local importMotionButton = toolbar:CreateButton(
	"AtlasMotionImport",
	"Import one Mixamo FBX animation onto the selected R15 rig. Publishing remains a separate review step.",
	""
)

local function findSelectedR15Rig()
	for _, item in ipairs(Selection:Get()) do
		local model = item:IsA("Model") and item or item:FindFirstAncestorOfClass("Model")
		if model then
			local humanoid = model:FindFirstChildOfClass("Humanoid")
			if humanoid and humanoid.RigType == Enum.HumanoidRigType.R15 then
				return model
			end
		end
	end
	return nil
end

importMotionButton.Click:Connect(function()
	local rig = findSelectedR15Rig()
	if not rig then
		warn("[Atlas Motion] Select an R15 character model with a Humanoid before importing.")
		return
	end
	task.spawn(function()
		local ok, imported = pcall(function()
			return plugin:ImportFbxAnimationAsync(rig, true)
		end)
		if not ok then
			warn("[Atlas Motion] FBX import failed: " .. tostring(imported))
			return
		end
		if not imported then
			warn("[Atlas Motion] Import dialog closed or returned no animation.")
			return
		end
		if imported:IsA("KeyframeSequence") then
			imported.Name = "AtlasImportedMotion"
		end
		Selection:Set({ imported })
		warn("[Atlas Motion] Animation imported onto the selected R15 rig. Review it in Animation Editor, then publish to Roblox to obtain its real asset ID.")
	end)
end)

local function createGameObject(payload)
	local name = tostring(payload.name or "BlenderObject")
	local mode = tostring(payload.mode or "prop") -- prop | character | tool
	local interact = tostring(payload.interact_kind or "static") -- static | pickup | door | npc_patrol
	local size = payload.dimensions or {4, 4, 4}

	ChangeHistoryService:SetWaypoint("BlenderMCP Create " .. name)

	local model = Instance.new("Model")
	model.Name = name

	local rootPart = Instance.new("Part")
	rootPart.Name = (mode == "character") and "HumanoidRootPart" or ((mode == "tool") and "Handle" or "PrimaryMesh")
	rootPart.Size = Vector3.new(math.max(0.5, size[1] or 4), math.max(0.5, size[3] or 4), math.max(0.5, size[2] or 4))
	rootPart.Position = Vector3.new(0, (rootPart.Size.Y * 0.5) + 2, 0)
	rootPart.Anchored = (mode == "prop" and interact ~= "pickup")
	rootPart.Material = Enum.Material.SmoothPlastic
	rootPart.Parent = model

	local sa = Instance.new("SurfaceAppearance")
	sa.Name = "BlenderPBR"
	sa.Parent = rootPart

	if mode == "character" then
		local head = Instance.new("Part")
		head.Name = "Head"
		head.Size = Vector3.new(1.5, 1.5, 1.5)
		head.Position = rootPart.Position + Vector3.new(0, rootPart.Size.Y * 0.5 + 0.75, 0)
		head.Parent = model

		local weld = Instance.new("Motor6D")
		weld.Name = "Neck"
		weld.Part0 = rootPart
		weld.Part1 = head
		weld.C0 = CFrame.new(0, rootPart.Size.Y * 0.5 + 0.75, 0)
		weld.Parent = rootPart

		local hum = Instance.new("Humanoid")
		hum.DisplayName = name
		hum.WalkSpeed = 16
		hum.Parent = model

		local animator = Instance.new("Animator")
		animator.Parent = hum

		if interact == "npc_patrol" then
			local ai = Instance.new("Script")
			ai.Name = "NPCPatrolAI"
			ai.Source = [[
local hum = script.Parent:WaitForChild("Humanoid")
local root = script.Parent:WaitForChild("HumanoidRootPart")
local origin = root.Position
while task.wait(3) do
	if hum.Health <= 0 then break end
	local target = origin + Vector3.new(math.random(-18, 18), 0, math.random(-18, 18))
	hum:MoveTo(target)
end
]]
			ai.Parent = model
		end
		model.PrimaryPart = rootPart
		model.Parent = workspace
	elseif mode == "tool" then
		local tool = Instance.new("Tool")
		tool.Name = name
		rootPart.Parent = tool
		model:Destroy()
		tool.Parent = game:GetService("StarterPack")
		Selection:Set({tool})
		return { ok = true, instance = tool:GetFullName(), mode = "tool" }
	else
		if interact == "pickup" then
			local prompt = Instance.new("ProximityPrompt")
			prompt.ActionText = "Pick Up " .. name
			prompt.ObjectText = name
			prompt.Parent = rootPart
			local scr = Instance.new("Script")
			scr.Name = "PickupScript"
			scr.Source = [[
script.Parent.Triggered:Connect(function(player)
	warn(player.Name .. " picked up " .. script.Parent.Parent.Parent.Name)
	script.Parent.Parent.Parent:Destroy()
end)
]]
			scr.Parent = prompt
		elseif interact == "door" then
			local prompt = Instance.new("ProximityPrompt")
			prompt.ActionText = "Open / Close"
			prompt.ObjectText = name
			prompt.Parent = rootPart
			local scr = Instance.new("Script")
			scr.Name = "DoorToggleScript"
			scr.Source = [[
local part = script.Parent.Parent
local open = false
script.Parent.Triggered:Connect(function()
	open = not open
	part.CanCollide = not open
	part.Transparency = open and 0.65 or 0
end)
]]
			scr.Parent = prompt
		end
		model.PrimaryPart = rootPart
		model.Parent = workspace
	end

	Selection:Set({model})
	return { ok = true, instance = model:GetFullName(), mode = mode }
end

local function handleCommand(cmd)
	local kind = cmd.type
	if kind == "ping" then
		return { ok = true, studio = true, place = game.Name }
	elseif kind == "execute_luau" then
		local fn, err = loadstring(tostring(cmd.code or ""))
		if not fn then
			return { ok = false, error = tostring(err) }
		end
		local ok, res = pcall(fn)
		return { ok = ok, result = tostring(res) }
	elseif kind == "create_game_object" then
		return createGameObject(cmd)
	end
	return { ok = false, error = "Unknown command: " .. tostring(kind) }
end

task.spawn(function()
	while true do
		if active then
			local ok, resp = pcall(function()
				local placeParam = HttpService:UrlEncode(tostring(game.Name or ""))
				return HttpService:GetAsync(MCP_URL .. "/poll?place=" .. placeParam, true)
			end)
			if ok then
				if not wasConnected then
					wasConnected = true
					warn("[BlenderMCP] Connected to Atlas/MCP bridge (" .. MCP_URL .. ")")
				end
				if resp and resp ~= "" and resp ~= "null" then
					local decodedOk, cmd = pcall(function()
						return HttpService:JSONDecode(resp)
					end)
					if decodedOk and type(cmd) == "table" and cmd.id then
						local cmdOk, result = pcall(handleCommand, cmd)
						if not cmdOk or type(result) ~= "table" then
							result = { ok = false, error = tostring(result) }
						end
						result.id = cmd.id
						pcall(function()
							HttpService:PostAsync(
								MCP_URL .. "/result",
								HttpService:JSONEncode(result),
								Enum.HttpContentType.ApplicationJson
							)
						end)
					end
				end
			elseif wasConnected then
				wasConnected = false
				warn("[BlenderMCP] Waiting for Atlas/MCP bridge (" .. MCP_URL .. ")...")
			end
		end
		task.wait(0.35)
	end
end)
