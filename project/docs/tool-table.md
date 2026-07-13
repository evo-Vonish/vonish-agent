# VonishAgent 工具总表

共 56 个工具。列:名称 · 类别 · 需确认 · 当前超时(s) · 必填参数 · 描述(截断)

| # | 名称 | 类别 | 确认 | 超时 | 必填参数 | 描述 |
|---|---|---|---|---|---|---|
| 1 | analyze_reference_deck | artifact |  | 30 | deck_path | Analyze a reference .pptx (e.g. one the user uploaded) and extract a style profile: slide … |
| 2 | experiment_svg_route | artifact |  | 30 | deck_path | EXPERIMENTAL (Phase 3, not the main pipeline): render an existing deck through the SlideIR… |
| 3 | generate_document | artifact |  | 30 | title,sections | Generate a polished, native-editable .docx through the VonishAgent DOCX Artifact Engine. P… |
| 4 | generate_presentation | artifact |  | 30 | title,theme_id,slides | Generate a polished, native-editable .pptx through the VonishAgent PPT Artifact Engine. Yo… |
| 5 | generate_workbook | artifact |  | 30 | title,sheets | Generate a native, formula-correct .xlsx through the VonishAgent XLSX Artifact Engine. Pro… |
| 6 | list_document_options | artifact |  | 30 | — | List the built-in document themes and section templates for the DOCX Artifact Engine. Call… |
| 7 | list_presentation_options | artifact |  | 30 | — | List the built-in presentation themes and layout recipes available to the PPT Artifact Eng… |
| 8 | list_spreadsheet_options | artifact |  | 30 | — | List the built-in spreadsheet themes (colour palettes) for the XLSX Artifact Engine. Call … |
| 9 | patch_presentation | artifact |  | 30 | deck_path,slide_index,operations | Apply a targeted, element-level edit to a deck previously created with generate_presentati… |
| 10 | revert_presentation | artifact |  | 30 | deck_path,version_id | Roll a deck (made with generate_presentation) back to an earlier saved version. Every gene… |
| 11 | review_presentation | artifact |  | 30 | deck_path | Run the L3 design judge over an existing generated deck and attach a structured design rev… |
| 12 | browser_action | browser |  | 30 | session_id,action | Execute one browser action inside an existing session. The action object is passed to the … |
| 13 | browser_close | browser |  | 30 | session_id | Close a Browser Runtime session and persist its trace if available. |
| 14 | browser_open | browser |  | 30 | url | Open a URL in the local snapshot-driven browser runtime and create a browser session. Use … |
| 15 | browser_snapshot | browser |  | 30 | session_id | Capture a compact browser snapshot for a session: URL, title, viewport, interactive elemen… |
| 16 | browser_status | browser |  | 30 | — | Check the local Browser Runtime health and active sessions. Use before interactive browser… |
| 17 | apply_patch | file_ops | ✓ | 30 | patch | Apply a unified diff patch string to one or more files. Supports multi-file patches and mu… |
| 18 | delete_file | file_ops | ✓ | 30 | path | Delete a file in the workspace. Cannot delete the workspace root or .workspace/ system dir… |
| 19 | edit_file | file_ops | ✓ | 30 | path,old_string,new_string | Edit a file in the workspace by applying specified changes. |
| 20 | file_read | file_ops |  | 30 | path | Read a workspace file. Text files return content (auto-decoded utf-8/utf-8-sig/gbk/gb18030… |
| 21 | write_to_file | file_ops | ✓ | 30 | path,content | Create or overwrite a file in the workspace with the given content. For new files, use thi… |
| 22 | ipython | python_ops |  | 30 | code | Execute Python code in a persistent IPython kernel bound to the current conversation works… |
| 23 | research | research |  | 240 | query | Run a high-level research workflow over the existing Research Core search/fetch/evidence p… |
| 24 | cmd | shell_ops |  | 30 | command | Execute a Windows CMD command through cmd.exe. Use for .bat/.cmd scripts, percent-variable… |
| 25 | powershell | shell_ops |  | 30 | command | Execute a Windows PowerShell command with UTF-8 output. Preferred for filesystem, process,… |
| 26 | shell_command | shell_ops |  | 30 | command | Execute a command in the workspace environment. On Windows this defaults to PowerShell; pa… |
| 27 | CRAZY_for_tool_results | system |  | 30 | — | Temporarily expand all stored tool results into the model context. Use before final synthe… |
| 28 | ask_user_question | system |  | 30 | question,options | Ask the user a clarification question and pause until they respond. Use when info is insuf… |
| 29 | context_map | system |  | 30 | — | Inspect the current recallable context map without expanding raw content. Use this before … |
| 30 | custom_context_recall | system |  | 30 | targets,reason | Recall precise raw or structured context by target list. Supports tool_result, chat_messag… |
| 31 | expand_tool_result | system |  | 30 | — | Retrieve the complete stored content of a previously truncated tool result. Use only when … |
| 32 | focus_tool_results | system |  | 30 | — | Open a targeted expansion window for tool results by id, tool name, query/grep text, statu… |
| 33 | list_artifact_skills | system |  | 30 | — | List bundled production skills available to the agent, including artifact skills (DOCX/XLS… |
| 34 | load_mode | system |  | 30 | modes | Load one or more tool MODES for this conversation. Infrequently-used tools are grouped int… |
| 35 | pin_memory | system |  | 30 | target | Pin a user constraint, file, decision, unresolved error, plan, or note so it stays visible… |
| 36 | read_artifact_skill | system |  | 30 | skill | Read bundled production skill instructions. Supports artifact skills (docx/xlsx/pdf/pptx) … |
| 37 | recall_maximum | system |  | 30 | reason | Activate MAX recall mode for a short window and expand as much relevant stored context as … |
| 38 | request_approval | system |  | 30 | title,plan | Request user approval before executing a risky plan. Agent pauses until the user responds. |
| 39 | set_todo_list | system |  | 30 | mode | Create, update, or read the current task todo list. Use for complex multi-step tasks. |
| 40 | unpin_memory | system |  | 30 | targetId | Deactivate one pinned memory item by pin id. |
| 41 | visual_asset_fetch | visual_asset |  | 30 | asset_id | Download a chosen search candidate's full image bytes into the workspace content-addressed… |
| 42 | visual_asset_prepare | visual_asset |  | 30 | path | Process a previously fetched asset with Pillow: resize/crop to a target size, and optional… |
| 43 | visual_asset_search | visual_asset |  | 30 | query | Search image providers for candidate pictures and return ONLY thumbnails + metadata (title… |
| 44 | deep_research | web_ops |  | 240 | query | Run the full research pipeline: multi-engine search → concurrent crawl → dedupe → evidence… |
| 45 | web_fetch | web_ops |  | 180 | — | Fetch one or more web pages and extract clean, purified main-content text. Crawls all URLs… |
| 46 | web_scrape | web_ops |  | 240 | url | Fetch a web page with Scrapling and return structured content. Three modes: 'reader' (defa… |
| 47 | web_search | web_ops |  | 30 | query | Search the web across multiple engines (Brave/Google/Bing/DuckDuckGo/Wikipedia) with inten… |
| 48 | create_directories | workspace |  | 30 | paths | Create directories in the workspace. Cross-platform safe. Prefer this over shell mkdir, es… |
| 49 | git_checkpoint | workspace |  | 30 | kind,message | Create an explicit Agent checkpoint in the hidden Shadow Git timeline. Use only for meanin… |
| 50 | git_diff | workspace |  | 30 | — | Read Git diffs for the current workspace. Supports working tree, staged changes, a file, o… |
| 51 | git_history | workspace |  | 30 | — | Read Git history for the current workspace. Combines log and blame modes. |
| 52 | git_status | workspace |  | 30 | — | Inspect the current workspace Git status. Use before summarizing changes, reviewing modifi… |
| 53 | list_directory | workspace |  | 30 | — | List files and directories in the workspace. Supports recursive listing up to a configurab… |
| 54 | open_artifact | workspace |  | 30 | path | Present a generated or modified workspace artifact to the user by opening it in the right-… |
| 55 | search_workspace | workspace |  | 30 | pattern | Search text patterns across files in the workspace. Use to locate code, config, errors, or… |
| 56 | snapshot | workspace |  | 30 | — | Take a snapshot of the workspace file tree. Returns a list of files with their sizes and m… |