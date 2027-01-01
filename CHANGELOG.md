# DST Docker changelog

## [17.0.8]

- Restore compatible NextGen database backups while retaining the archive's stock map partition assignments.
- Name Hagga sietches and Deep Desert instances. Disable extra Deep Deserts without deleting their saves.
- See each partition's activity separately in Live Maps and see when live places are updating.
- Set Security Zones per map, view per-map INIs under MapSettings in File Browser, and restore stored bases across supported partitions.
- Manage Item packages before selecting a character, and find Log Exports under Server Updates.

## [17.0.7.1]

- Paste item lists from the Dune Awakening Database directly into Give Package. Keep the original names and x quantities, then review before saving.
- Reduce CPU usage and speed up automatic refreshes while the Docker management page is open.
- Restore missing Atreides and Harkonnen vendor unlocks by changing or reapplying your faction rank.
- Choose how to finish The War Profiteer or keep your existing decision. Clear or restore the stuck Atreides journal card after sparing Ambrose.

## [17.0.7]

- Reduce CPU spikes from RabbitMQ health checks while hosting and playing on the same PC. Existing brokers pick up the change on their next managed battlegroup start.

## [17.0.6]

- Choose whether players can restore stored bases across allowed maps in the same battlegroup.
- See whether saving a Landsraad task goal updated the current term. The game checks House claims when a faction makes its next contribution.
- Open the experimental Dune Base Builder from Blueprint export, and keep backup dates readable alongside file sizes.
- Browse Journey nodes with the shared Windows controls and see which augments qualify for Max Augment Attributes.
- See Docker settings-save results and when matching player INI files are needed.

## [17.0.5]

- Include the Base Reconstruction Tool steps in the Across the Gap and Taxation / Exchange Journey presets.
- Atlas shows when a map is unloaded, pauses live reads, and resumes updates when the map is ready.

## [17.0.4.1]

- Use Global restores the current Global value. Different from Global shows only the selected map's differences, including unsaved edits.
- Track players, vehicles, storms and worms more smoothly across all three maps. Live positions stay in memory and update independently of slower map scans.
- Reuse verified map discovery after updates and refresh it when the game process changes.
- Enabled Live Maps keep collecting positions even without viewers. The shared collector budget remains 5% of host CPU. Disable Maps stops collection without stopping the game.
- When upgrading from 17.0.4, run the installer because the older updater only recognizes three-part versions.

## [17.0.4]

- Limit Atlas collection and map readers together across the host. See the CPU budget and switch maps off in Setup or Settings.
- Share live reads across viewers, skip hidden resource categories and keep one-second position updates on schedule.
- Keep loaded maps when navigating away. Hidden maps release collection unless you select Keep this map live.
- Keep the Atlas live refresh interval across Docker restarts, map changes and browser reloads.
- Inherit Global World Rules individually. DST backs up old map copies and compares them with Global once during migration. Saved overrides survive later Global changes until you clear them.
- Zoom into the 8K Hagga Basin map and explore Deep Desert and Polar Sink at up to 16K detail.
- Browse map layers and places separately, keep update times visible, and see map points sooner while data loads.
- Keep point-of-interest selections independent for Deep Desert, Hagga Basin and Polar Sink.
- Keep the Live state map loaded when switching sections and remember the **Keep this map live** setting.
- Follow smoother live markers and see recorded storm trails on supported maps.
- Open the matching Game.ini or Engine.ini player instructions from World Rules or Additional Rules.
- Sign in, browse, and edit files in File Browser while the game server restarts.
- Apply custom base backup durations to each map’s own game settings at startup and preserve explicit global cooldown overrides.

## [1.1.18]

- Recover fresh map readiness reports when older Director log entries cannot be read after a restart.
- Identify the map holding up startup and show unstarted maps as pending if the wait fails.

## [1.1.17]

- Edit in-game settings by map in Server Settings. Additional settings have their own list and search.
- Adjust values with switches, sliders and exact numbers. Review related controls and undo edits before saving.
- Choose a difficulty preset, adjust the multiplayer Landsraad cycle and tune sandworm threat from movement and harvesting.
- Set independent clocks for Hagga Basin and Deep Desert. Polar Sink keeps its natural cycle, independent of those settings.
- Choose parallel or cascading startup independently of memory balancing. Maps shut down together and show Stopping while unloading.
- Complete Blood and Ice for an offline player and unlock the four campaign devices while leaving optional contracts available.
- Choose base backup maps and select automatic Coriolis rotation or any layout from 0 through 11.
- Switch difficulty without losing independent edits, restore Custom values and keep Save visible while scrolling.
- Add Hagga Sietches with distinct names and choose PvP separately for each Deep Desert.
- Copy saved player settings for Game.ini and Engine.ini separately from Player Compatibility.
- Match Server Settings and sidebar text to Appearance, with compact footer actions and grouped player instructions.

## [1.1.16]

- Repair missing map entries on battlegroup start or restart, including Polar Sink for Going with the Flow.
- Use the global landclaim segment limit for Hagga Basin, Polar Sink, and Deep Desert unless a map has its own override.
- Start Overmap and Hagga Basin first with Memory Balancing, followed by other selected maps and then Deep Desert.
- Show queued and starting maps separately from startup failures.
- Keep saved settings readable during server operations when the settings service is available.

## [1.1.15]

- Apply saved server settings when re-enabling DST configuration management, with a restart confirmation for running battlegroups.
- Use Restart Battlegroup for routine INI changes.

## [1.1.14]

- Restore older world backups using the installed game version before starting maps.
- Keep the Server updates buttons aligned when the update check returns a result.

## [1.1.13]

- Support optional Regis Tanks on Funcom Linux server build 2207598 in Dune: Awakening 1.6.05.1.
- Check for and apply Funcom server updates from Server updates. Automatic updates during scheduled restarts remain available.
- Reserve start, stop, restart, and update controls for Owners. Admins retain player management and Players retain access to their own character.
- Refresh the item catalog and remove obsolete Chromium vehicle kits.

## [1.1.12] - 2026-12-16

### Fixed
- Check Steam directly when the cached build metadata does not show an update.
- Support optional Regis Tanks on Funcom Linux server image 2205802.
- Update Vite to address a security advisory.

### Changed
- Add an emote and three cosmetics, and refresh item display names.

## [1.1.11]

- Grant every available specialization keystone and apply the right reward effects, including Without Rhythm.
- Show the Deep Desert base-backup opt-in under Allowed Maps.
- Separate guided battlegroup controls and character transfer rules from the full Director YAML editor. Review the advertised player address and edit the Director settings in the portal or in vi.

## [1.1.10]

- Restore incoming character transfers by configuring Hagga Basin's Director instancing mode.
- Fix faction rank grants, faction resets, and story contract completion presets.
- Fix Testing Station unlocks and challenge tier updates.
- Count online players on their current map and make the item Augments picker collapsible.
- Keep Polar Research patents out of All Building Sets so their normal progression applies.
- Restore water-volume and durability editing for empty Literjons, including all Hajra tiers and the Decaliterjon.

## [1.1.9]

- Add Edit and Edit Director to Docker Commands for character transfer settings.
- Save Director transfer settings across battlegroup restarts.

## [1.1.8]

- Update DST Docker for the Funcom Dune 1.6.0.2 dedicated server patch.
- Update optional Regis Tank support for Funcom server build 2201293.
- Update website and WebUI dependencies to address security advisories.

## [1.1.7]

- Apply the saved WSL RAM limit from Commands with a full WSL restart and verify the effective ceiling after startup.

## [1.1.6]

- Show all 160 augmentation schematics and their remaining crafting uses in Research after granting them. Each max-level grant adds one use per schematic.

## [1.1.5]

- Add Polar Sink terrain, player positions, Glacial Ice, and a Blizzards layer to Live Maps.
- Support optional Regis Tanks on Funcom dedicated server build 2196818.
- Update the Insulated Carrier Ornithopter Main Hull Mk6 name and icon and rename its schematic.
- Preserve saved map IDs when updating existing Docker worlds to the latest Funcom server build.
- Let operators dismiss past server update banners and keep their records in Operations.
- Keep browser updates connected after installing DST Docker with elevated permissions.

## [1.1.4]

- Add Funcom’s new maps to Docker worlds through the server update, including Polar Sink and The Facility.

- Support optional Regis Tanks on the Blood and Ice dedicated server build.

- Keep Docker management available when backup cleanup is interrupted. Resume the recorded cleanup from Database.

- Update Blood and Ice item names, cosmetics, and compatible augments in Player Admin.
- Add Polar, Chromium, and Longhaul vehicle kits with compatible cold-weather parts, cargo, and boosters.
- Fix Set Ammo for dart weapons such as Bjondax Hunter and Clean Harvest. Power-only weapons stay out of Set Ammo.
- Add Polar Sink Sub-Fief and cold settings, separate landclaim limits for each map, and Polar Sink support for custom backup allowlists.
- Verify Land Claim Timer saves against the server file and retain the requested value when the server cannot confirm it.

## [1.1.3]

- Let Admin accounts sign in to the management portal and reach the tools their role allows.
- Show the existing Windows public-IP loopback route even when player access is set to Private / LAN.
- Fill in the detected public IPv4 address during first-time setup and let the user edit it.

## [1.1.2]

- List available external switches for Own LAN address and block saving when the selected switch is unavailable.
- Fix joining password-protected worlds after character creation.
- Disable the Docker loopback target when Docker shares the Windows LAN address.

## [1.1.1]

- Restore database backup downloads after Docker image-cache cleanup.
- Name new database backups with the battlegroup identifier and UTC timestamp, and preserve the identifying name when downloading the .backup file.
- Start the Docker manager before opening the portal after an install or upgrade.

## [1.1.0]

- Prevent Tailscale HTTPS timeouts on WSL by applying the compatible MTU during setup and at startup when the affected default is in use.
- Show a save confirmation and return to sign-in after you change the character link on your own portal account.

- Open the portal from a desktop or applications-menu shortcut on native Linux.

## [1.0.24]

- Replace the picomatch dependency with the same file-pattern matcher used by DST for Windows.

## [1.0.23]

- Save Keep Maps Warm changes immediately and apply them in the background. Keep working on other maps while the latest choice per map takes effect. Turning Warm off lets the Director unload the map when it is empty.
- Open Keep Maps Warm directly from its own tab in Map management.

## [1.0.22]

- Allow redeploying the installed DST Docker release from the portal while leaving the battlegroup running.

## [1.0.21]

- Search Complete Contracts by in-game contract or chain name and find 13 additional supported contracts.
- Clarify that the battlegroup can stay running during portal updates and the portal restarts automatically.

## [1.0.20]

- Keep portal installation and updates working while the battlegroup is running.
- Restore missing cosmetic grant entries, including the Contagion Cowl and Contagion Visor.
- Add the emote picker for granting selected emote items to server characters.

## [1.0.19]

- Copy Windows Explorer paths for WSL backup folders while retaining Linux paths for other devices.
- Keep backup mirroring working when an older manager image is no longer available.

## [1.0.18]

- Set up browser HTTPS from Settings, download the public certificate and follow device trust instructions before switching connections.
- Let Docker Owners and Admins adjust Live Map refresh timing and control live collection and snapshots.
- Restore SQL editor access for Docker Owners.

## [1.0.17]

- Remove the Windows-only Widget mode entry from the Docker portal.

- Show the Docker portal version in the sidebar footer.
- Restore character-linked Player accounts and the Player Portal alongside Owner and Admin access.

## [1.0.16]

- Clear the completed-update message and Reload portal button once the updated portal is loaded.

## [1.0.15]

- Notify portal users when a DST Docker update is available, with a direct link to update settings.
- Detect the private host address during browser setup without requiring the desktop launcher.
- Add a direct Funcom account link to the service-token step.
- Show clearly labelled setup links without listing Docker bridge addresses.
- Provide the current Owner-creation link from the hosting window when no Owner account exists.
- Keep failed server preparation from being reported as successful when containers were only partly prepared.

## [1.0.14]

- Reuse the existing portal installation when the installer is run under a different Linux user, keeping desktop hosting and browser updates connected.
- Prevent another installation folder from taking over the same portal.
- Explain an unavailable host updater without incorrectly suggesting that public releases require GitHub sign-in.
- Make public installation commands the primary README instructions.

## [1.0.13]

- Keep Shut down host and Create desktop shortcut available on supported WSL hosts after installation.
- Prepare the host connection before the management portal first starts.
- Clarify optional installation count sharing, what is shared, and how connection IP addresses are handled.

## [1.0.12]

- Compare installed and latest DST Docker versions in Settings and update the portal from the browser after stopping the battlegroup.
- Show update progress, reconnect after the portal restarts, and confirm the installed version while retaining saved server data and accounts.
- Load and save the Docker anonymous usage preference from Settings.
- Report successful server-settings saves without a missing-backup-path error.
- Match map settings to the Windows layout with Map and Settings file selectors and full-width vertical setting rows.

## [1.0.11]

- Keep setup pages scrollable so Back and Next stay reachable in short browser windows.
- Support mouse-wheel and keyboard scrolling through the wizard on desktop and narrow screens.

## [1.0.10]

- Show the detected Docker IP during first-run setup and fill the Private / LAN server address automatically.
- Preserve saved and manually entered addresses, keep private detection out of Public / External, and offer retry when detection is unavailable.

## [1.0.9]

- Hold Installation check until official game files finish downloading and verifying, then enable Next automatically.
- Offer Private / LAN and Public / External in server setup, with a required address, matching guidance and a review of the selected access.

## [1.0.8]

- Guide fresh installations through numbered setup stages with Back/Next controls and a settings review before preparing the server.
- Keep the management portal hidden until setup finishes, with saved progress and clear errors when preparation needs attention.

## [1.0.7]

- Recover SteamCMD 0x6 download failures automatically with manifest cleanup and bounded retries.
- Prepare fresh WSL imports and continue Docker installation after a confirmed distribution restart.
- Avoid imported Ubuntu first-boot setup stalls while preserving existing WSL settings.
- Add anonymous installation counting with a Settings opt-out, six-hour reporting and a manual refresh tool.

## [1.0.6]

- Keep manual Warm independent of Follow Overmap: enabling Warm selects Keep running, and disabling it selects On demand.
- Keep the Warm toggle and map mode controls consistent when switching between manual and automatic warming.

## [1.0.5]

- Configure private or public player access, detect the public IP, and show the Docker address to use for router forwarding.
- Use TCP 31982 and UDP 7777Ã¢â‚¬â€œ7810 for player connections and propagate address changes across the game services.
- Confirm before applying player-access changes that restart the server.
- Configure the WSL LAN address and explicitly choose the same-PC public-IP loopback target from Settings.
- Keep loopback controls visible during refreshes and reopen the console through a reachable local address.
- Collapse the map list and access additional map tools near the top of the page.
- Repair local backup mirror folder preparation and show Configuring consistently during map startup.

## [1.0.4]

- Keep Game.ini and Engine.ini global, with separate Custom Server Settings for each Hagga and Deep Desert partition.
- Update Tank compatibility for Funcom 1.5.20.2.
- Show current player counts and server update availability on Server Overview.
- Use current memory usage when admitting map starts and show the final result of map operations.
- Clarify map startup modes and WSL storage capacity.

## [1.0.3]

- Keep stopped containers from blocking backup imports.
- Show original filenames for newly imported backups in backup lists and restore choices.
- Clarify required game ports and optional browser access.

## [1.0.2]

- Keep Overmap first in the Game Servers list.
- Set a lower WSL RAM ceiling from Settings, with changes applied at the next WSL restart.
- Choose a preferred Windows browser for the desktop launcher without changing the system default.
- Sort maps by name, status, players, mode, RAM usage or swap usage.
- Document a Chrome video playback workaround for simultaneous portal and video use.

## [1.0.1]

- Fix server update staging and recovery, including Tank compatibility with Funcom 1.5.20.1.
- Show update progress, console output and retained results through Details.
- Simplify map settings with inline resource editors, preserved drafts and feedback beside each action.
- Apply supported RAM, CPU and swap changes live, and save settings while maps run.
- Remove redundant confirmations and fix hosting-menu prompts and shutdown status.
- Add optional Tailscale private access and public HTTPS Funnel access with shareable links and map QR codes.
- Align Docker CI with its Linux runtime.

## [1.0.0]

- Host Dune Awakening servers on Linux and Windows WSL with setup and administration in the browser.
- Manage map memory, startup modes and global or per-map gameplay settings.
- Manage players, bases, vehicles, backups, server updates and scheduled restarts.
- Sign in with Owner and Admin accounts over HTTP, with optional HTTPS.
- Start hosting from a Windows desktop icon and shut down the battlegroup, containers and WSL from Commands.
