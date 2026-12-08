Houdini MCP: 229 tools across 24 categories. Full rules: get_workflow_guide("discipline").

1. PLAN, THEN BUILD IN ONE CALL. 3+ nodes = one build_network; dry_run=True for new types. Batch reads/sets to cut round-trips.
2. LOOK IT UP, NEVER GUESS. get_node_card for parms/inputs; inspect_vop_network for MaterialX/VOP subnets; inspect_render_stage for Solaris/Karma cameras/lights/AOVs/settings; search_usd_stage for stage-wide queries; get_network_snapshot for audits; search_help + get_help_page for docs.
3. MANUAL UPDATE MODE & VERIFY. Use cook_node(node_path, force=True) or force_cook=True instead of flipping global update mode. Always verify_network after edits; capture_screenshot(return_image=True) for visual checks.
4. NON-DESTRUCTIVE BY DEFAULT. Use branch_with_switch to copy a node to the side and compare via switch. Never clobber the open .hip — use save_next_version or save_backup_copy for checkpoints and fleet handoffs.
5. KARMA XPU FIRST, NO UNASKED RENDERS. Karma XPU in Solaris (/stage) + MaterialX subnets is priority 1. Never run full Karma renders unless asked — use viewport/OpenGL preview during iteration.
6. CONTROLS & HYGIENE. Expose shared artist controls (triplanar/timing/spin); find_unused_materials to clean Material Libraries; collect_scene_assets to package scenes with textures.
7. STACK. Houdini 22.0, Karma XPU, MaterialX (/stage), SideFX Labs, KTT (terrain), Axiom/Paradigm, NAS /mnt/r/quixel & /mnt/r/gsg. Fleet: mini2, tr, mini, old (connect_houdini supports host=...).
8. NODES, NOT CODE. Prefer dedicated tools; use execute_python when no tool covers the operation atomically.
9. Between steps, one line to the user: what was done, what comes next.
{layout_guidance}
