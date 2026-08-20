import sys, asyncio, traceback
from openai import NOT_GIVEN
from opencc import OpenCC
from typing import Optional
from random import choice
from GalTransl import LOGGER, LANG_SUPPORTED
from GalTransl.ConfigHelper import CProjectConfig, CProxyPool
from GalTransl.CSentense import CSentense, CTransList
from GalTransl.Cache import save_transCache_to_json
from GalTransl.Dictionary import CGptDict
from GalTransl.Utils import find_most_repeated_substring
from GalTransl.Backend.BaseTranslate import BaseTranslate
from GalTransl.COpenAI import COpenAIToken, normalize_sakura_endpoints
from GalTransl.Backend.Prompts import (
    Sakura_TRANS_PROMPT,
    Sakura_SYSTEM_PROMPT,
    Sakura_TRANS_PROMPT010,
    Sakura_SYSTEM_PROMPT010,
    GalTransl_SYSTEM_PROMPT,
    GalTransl_TRANS_PROMPT,
    GalTransl_TRANS_PROMPT_V3,
)
from GalTransl.TerminalOutput import should_print_translation_logs


class CSakuraTranslate(BaseTranslate):
    # init
    def __init__(
        self,
        config: CProjectConfig,
        eng_type: str,
        endpoint: str,
        proxy_pool: Optional[CProxyPool],
    ):

        super().__init__(
            config=config,
            eng_type=eng_type,
            proxy_pool=proxy_pool,
        )
        # transl_dropout
        if val := config.getKey("gpt.transl_dropout"):
            self.transl_dropout = val
        else:
            self.transl_dropout = 0
        # token_limit
        if val := config.getKey("gpt.token_limit"):
            self.token_limit = val
            import tiktoken

            self.tokenizer = tiktoken.get_encoding("o200k_base")
        else:
            self.token_limit = 0
            self.tokenizer = None

        self.opencc_hist = None
        if self.target_lang == "Simplified_Chinese":
            self.opencc = OpenCC("t2s.json")
        elif self.target_lang == "Traditional_Chinese":
            # s2twp 帶台灣用語詞組轉換（軟件→軟體）；s2tw 只轉字形
            self.opencc = OpenCC("s2twp.json")
            # 历史上文需喂回简体（模型以简体训练），缓存恢复的行用 tw2sp 反转
            self.opencc_hist = OpenCC("tw2sp.json")

        # 档案级主视角注入：项目根目录 视角表.csv（文件名,视角,性别,备注；* 为默认行）
        # 繁体维护，载入时 tw2s 转简；查无对应文件时静默不注入
        self.pov_map = {}
        self.pov_inject = config.getKey("gpt.povInject", True)
        try:
            import csv, os
            pov_path = os.path.join(config.getProjectDir(), "视角表.csv")
            if os.path.exists(pov_path):
                cc_tw2s = OpenCC("tw2s.json")
                with open(pov_path, encoding="utf-8-sig") as f:
                    for row in csv.reader(f):
                        if not row or row[0].strip().startswith(("#", "//")):
                            continue
                        fname = row[0].strip()
                        if not fname or fname.startswith("文件名"):
                            continue
                        name = cc_tw2s.convert(row[1].strip()) if len(row) > 1 else ""
                        gender = cc_tw2s.convert(row[2].strip()) if len(row) > 2 else ""
                        note = cc_tw2s.convert(row[3].strip()) if len(row) > 3 else ""
                        if name:
                            self.pov_map[fname] = (name, gender, note)
                if self.pov_map:
                    LOGGER.info(f"视角表已载入：{len(self.pov_map)} 条")
        except Exception as ex:
            LOGGER.warning(f"视角表载入失败，跳过视角注入：{ex}")

        # 条件式语法提示：批次原文含使役/授受表现时注入一行方向提醒（默认关，DoE 验证中）
        self.grammar_hint = config.getKey("gpt.grammarHint", False)
        # DoE 用采样参数覆写；不设置时沿用 _set_temp_type 的引擎默认值
        self.temp_override = config.getKey("gpt.temperature", None)
        self.top_p_override = config.getKey("gpt.topP", None)
        # 固定采样种子（gold set 成对评测用；llama.cpp 单 slot 下可复现）
        self.seed_override = config.getKey("gpt.seed", None)

        # 路线图注入：项目根目录 路线图.json（{"文件归属":{文件名:路线名},"节点剧情":{路线名:摘要}}）
        # 繁体维护，载入时 tw2s 转简；查无归属或摘要为空时静默不注入（借鉴 my-GalTransl PlotRouteMap）
        self.route_files = {}
        self.route_plots = {}
        self.route_inject = config.getKey("gpt.routeInject", True)
        try:
            import json as _json, os
            route_path = os.path.join(config.getProjectDir(), "路线图.json")
            if os.path.exists(route_path):
                cc = OpenCC("tw2s.json")
                with open(route_path, encoding="utf-8") as f:
                    data = _json.load(f)
                self.route_files = {
                    k: cc.convert(v) for k, v in (data.get("文件归属") or {}).items()
                }
                self.route_plots = {
                    cc.convert(k): cc.convert(v)
                    for k, v in (data.get("节点剧情") or {}).items()
                }
                if self.route_files:
                    LOGGER.info(
                        f"路线图已载入：{len(self.route_files)} 个文件归属 / {len(self.route_plots)} 条路线剧情"
                    )
        except Exception as ex:
            LOGGER.warning(f"路线图载入失败，跳过路线注入：{ex}")

        self.last_translations = {}
        self.endpoint = endpoint
        self.api_timeout = 30
        self.rateLimitWait = 1
        if eng_type == "sakura-v1.0":
            self.system_prompt = Sakura_SYSTEM_PROMPT010
            self.trans_prompt = Sakura_TRANS_PROMPT010
        if "galtransl" in eng_type:
            self.system_prompt = GalTransl_SYSTEM_PROMPT
            self.trans_prompt = GalTransl_TRANS_PROMPT_V3
        self._apply_internal_prompt_template_overrides()
        self.init_chatbot(eng_type=eng_type, config=config)  # 模型初始化
        self._set_temp_type("precise")

        pass

    def init_chatbot(self, eng_type, config: CProjectConfig):
        from openai import RateLimitError, AsyncOpenAI
        import httpx
        import re

        backendSpecific = config.projectConfig["backendSpecific"]
        section_name = "SakuraLLM" if "SakuraLLM" in backendSpecific else "Sakura"
        backend_cfg = config.getBackendConfigSection(section_name)

        self.tokenStrategy = backend_cfg.get("tokenStrategy", "random")
        model_name = backend_cfg.get(
            "rewriteModelName", "sakura"
        )
        self.apiErrorWait = 0
        self.model_name = model_name if model_name else "sakura"

        cleaned_endpoints = normalize_sakura_endpoints(
            backend_cfg,
            self.endpoint if hasattr(self, "endpoint") else "",
        )

        self.client_list = []
        for endpoint in cleaned_endpoints:
            endpoint_url = endpoint[:-1] if endpoint.endswith("/") else endpoint
            base_path = "/v1" if not re.search(r"/v\d+$", endpoint_url) else ""
            
            ep_stream = True
            if "sakura-share" in endpoint_url:
                ep_stream = False

            if self.proxyProvider:
                from GalTransl.ConfigHelper import build_httpx_proxy_kwargs
                self.proxy = self.proxyProvider.getProxy()
                proxy_kwargs = build_httpx_proxy_kwargs(self.proxy.addr if self.proxy else None)
                client = httpx.AsyncClient(trust_env=False, **proxy_kwargs)
            else:
                client = httpx.AsyncClient(trust_env=False)

            chatbot = AsyncOpenAI(
                api_key="sk-sakura",
                base_url=f"{endpoint_url}{base_path}",
                max_retries=0,
                http_client=client,
            )
            token = COpenAIToken("sk-sakura", f"{endpoint_url}{base_path}", self.model_name, ep_stream)
            self.client_list.append((chatbot, token))

        if self.client_list:
            self.stream = self.client_list[0][1].stream

    def clean_up(self):
        self.pj_config.endpointQueue.put_nowait(self.endpoint)

    async def translate(self, trans_list: CTransList, gptdict="",filename=""):
        input_list = []
        max_repeat = 0
        retry_count = 0
        line_lens = []
        idx_tip = self._build_idx_tip(trans_list)
        for i, trans in enumerate(trans_list):
            tmp_text = trans.post_src.replace("\r\n", "\\n").replace("\n", "\\n")
            speaker_name=trans.get_speaker_name()

            if speaker_name != "":
                tmp_text = f"{speaker_name}「{tmp_text}」"
            input_list.append(tmp_text)
            _, count = find_most_repeated_substring(tmp_text)
            max_repeat = max(max_repeat, count)
            line_lens.append(len(tmp_text))
        input_str = "\n".join(input_list).strip("\n")

        self.restore_context(trans_list, self.contextNum, filename)

        prompt_req: str = self.trans_prompt
        prompt_req = prompt_req.replace("[Input]", input_str)
        prompt_req = prompt_req.replace("[Glossary]", gptdict)

        last_translation=""
        if filename in self.last_translations:
            last_translation:str = self.last_translations[filename]

        if self.eng_type in ["galtransl-v3"]:  # v3不使用多轮对话做上下文
            history = ""
            if last_translation:
                history = f"历史翻译：{last_translation}\n"
            prompt_req = prompt_req.replace(
                "[History]",
                self._get_route_block(filename)
                + self._get_pov_line(filename)
                + self._get_grammar_hint(input_str)
                + history,
            )

        messages = []
        messages.append({"role": "system", "content": self.system_prompt})
        if "sakura" in self.eng_type and last_translation:
            messages.append({"role": "user", "content": "(上轮翻译请求)"})
            messages.append({"role": "assistant", "content": last_translation})
        messages.append({"role": "user", "content": prompt_req})

        while True:  # 一直循环，直到得到数据
            self._check_stop_requested()
            if should_print_translation_logs(self.pj_config) and self.pj_config.active_workers == 1:
                print(f"-> 字典输入: \n{gptdict}")
                print(f"-> 翻译输入: \n{input_str}")
                print("-> 输出: ")

            resp = ""
            resp,token = await self.ask_chatbot(
                messages=messages,
                temperature=self.temperature,
                frequency_penalty=self.frequency_penalty,
                top_p=self.top_p,
                max_tokens=len(input_str) * 2,
                seed=int(self.seed_override) if self.seed_override is not None else NOT_GIVEN,
            )

            result_list = resp.strip("\n").split("\n")

            i = -1
            result_trans_list = []
            error_flag = False
            error_message = ""

            if len(result_list) != len(trans_list):
                error_message = f"翻译结果行数 与 原文行数 不一致"
                error_flag = True

            for line in result_list:
                if error_flag:
                    break
                i += 1
                # 本行输出不应为空
                if trans_list[i].post_src != "" and line == "":
                    error_message = f"第{i+1}句空白"
                    error_flag = True
                    break

                # 提取对话内容
                if trans_list[i].get_speaker_name() != "":
                    if "「" in line:
                        line = line[line.find("「") + 1 :]
                    if line.endswith("」"):
                        line = line[:-1]
                    if line.endswith("」。") or line.endswith("」."):
                        line = line[:-2]
                # 转换前的原始简体输出留给历史上文使用
                raw_line = line
                # 统一简繁体
                line = self.opencc.convert(line)
                # 还原换行
                if "\r\n" in trans_list[i].post_src:
                    line = line.replace("\\n", "\r\n")
                elif "\n" in trans_list[i].post_src:
                    line = line.replace("\\n", "\n")

                # fix trick
                if line.startswith("："):
                    line = line[1:]

                trans_list[i].pre_dst = line
                trans_list[i].post_dst = line
                trans_list[i].pre_dst_raw = raw_line
                trans_list[i].trans_by = self.eng_type
                result_trans_list.append(trans_list[i])

            if error_flag:
                try:
                    from GalTransl.server import record_runtime_error
                    record_runtime_error(
                        getattr(self.pj_config, "runtime_project_dir", self.pj_config.getProjectDir()),
                        kind="parse",
                        message=error_message,
                        filename=filename,
                        index_range=idx_tip,
                        retry_count=retry_count + 1,
                        model=getattr(token, "model_name", self.model_name),
                        level="warning",
                    )
                except Exception:
                    pass

                if self.skipRetry:
                    self.reset_conversation()
                    LOGGER.warning(f"[{filename}:{idx_tip}]解析出错但跳过本轮翻译")
                    i = self._append_parse_failure_fallback_results(
                        trans_list,
                        0 if i < 0 else i,
                        result_trans_list,
                        self.eng_type,
                        proofread=False,
                        translate_failed_prefix="(Failed)",
                        translate_problem_message="翻译失败",
                    )
                else:
                    LOGGER.warning(f"[{filename}:{idx_tip}]错误的输出：{error_message}")

                    # 2次重试则对半拆
                    if retry_count == 2 and len(trans_list) > 1 and self.smartRetry:
                        retry_count -= 1
                        LOGGER.warning(
                            f"[解析错误][{filename}:{idx_tip}]连续2次出错，尝试拆分重试"
                        )
                        return await self.translate(
                            trans_list[: max(len(trans_list) // 3,1)],
                            gptdict,
                            filename=filename,
                        )
                    # 拆成单句后，才开始计算重试次数
                    retry_count += 1
                    # 5次重试则填充原文
                    if retry_count >= 5:
                        LOGGER.error(
                            f"[{filename}:{idx_tip}]单句循环重试{retry_count}次出错，填充原文"
                        )
                        i = self._append_parse_failure_fallback_results(
                            trans_list,
                            0 if i < 0 else i,
                            result_trans_list,
                            self.eng_type,
                            proofread=False,
                            translate_failed_prefix="(Failed)",
                            translate_problem_message="翻译失败",
                        )
                        return i, result_trans_list
                    # 2次重试则重置会话
                    elif retry_count % 2 == 0:
                        self.last_translations[filename]=""
                        LOGGER.warning(
                            f"[{filename}:{idx_tip}]单句循环重试{retry_count}次出错，重置会话"
                        )
                        self._check_stop_requested()
                        continue
                    continue
            else:
                retry_count = 0

            self._set_temp_type("precise")
            return i + 1, result_trans_list

    async def batch_translate(
        self,
        filename,
        cache_file_path,
        trans_list: CTransList,
        num_pre_request: int,
        retry_failed: bool = False,
        gpt_dic: CGptDict = None,
        proofread: bool = False,
        retran_key: str = "",
        translist_hit: CTransList = [],
        translist_unhit: CTransList = [],
    ) -> CTransList:

        if len(translist_unhit) == 0:
            return []

        if filename not in self.last_translations:
            self.last_translations[filename]=""

        i = 0
        trans_result_list = []
        len_trans_list = len(translist_unhit)
        transl_step_count = 0

        while i < len_trans_list:
            self._check_stop_requested()
            # await asyncio.sleep(1)

            effective_num_pre_request = self._get_effective_num_per_request(
                num_pre_request,
                proofread=proofread,
            )
            trans_list_split = translist_unhit[i : i + effective_num_pre_request]
            dic_prompt = (
                gpt_dic.gen_prompt(trans_list_split, type="sakura")
                if gpt_dic != None
                else ""
            )

            num, trans_result = await self.translate(trans_list_split, dic_prompt, filename)

            if self.transl_dropout > 0 and num == effective_num_pre_request:
                if self.transl_dropout < num:
                    num -= self.transl_dropout
                    trans_result = trans_result[:num]

            i += num if num > 0 else 0
            self.pj_config.bar(num)
            self._update_dynamic_num_per_request(
                requested_count=len(trans_list_split),
                completed_count=max(0, num),
                trans_result=trans_result,
                filename=filename,
                proofread=proofread,
            )
            transl_step_count += 1
            if transl_step_count >= self.save_steps:
                await save_transCache_to_json(
                    trans_result,
                    cache_file_path,
                    project_dir=getattr(
                        self.pj_config,
                        "runtime_project_dir",
                        self.pj_config.getProjectDir(),
                    ),
                )
                transl_step_count = 0

            trans_result_list += trans_result

            for trans in trans_result:
                if trans.pre_dst and "(Failed)" not in trans.pre_dst and "(翻译失败)" not in trans.pre_dst:
                    self._record_runtime_success(filename, trans)

            LOGGER.info("".join([repr(tran) for tran in trans_result]))
            LOGGER.info(
                f"{filename}: {str(len(trans_result_list))}/{str(len_trans_list)}"
            )

        return trans_result_list

    def _set_temp_type(self, style_name: str):
        if self._current_temp_type == style_name:
            return
        self._current_temp_type = style_name

        if style_name == "precise":
            temperature, top_p = 0.1, 0.8
            frequency_penalty = 0.1
        elif style_name == "normal":
            temperature, top_p = 0.4, 0.95
            frequency_penalty = 0.3

        if "galtransl" in self.eng_type:
            if style_name == "precise":
                temperature, top_p = 0.3, 0.8
                frequency_penalty = 0.1
            elif style_name == "normal":
                temperature, top_p = 0.6, 0.95
                frequency_penalty = 0.5

        self.temperature = temperature
        self.frequency_penalty = frequency_penalty
        self.top_p = top_p
        if getattr(self, "temp_override", None) is not None:
            self.temperature = float(self.temp_override)
        if getattr(self, "top_p_override", None) is not None:
            self.top_p = float(self.top_p_override)

    def _get_route_block(self, filename: str) -> str:
        """路线剧情提示块；查无归属或该路线摘要为空时返回空串（不注入）"""
        if not self.route_inject or not self.route_files:
            return ""
        import re as _re
        key = filename if filename in self.route_files else _re.sub(r"_\d+$", "", filename)
        route = self.route_files.get(key, "")
        plot = self.route_plots.get(route, "") if route else ""
        if not plot:
            return ""
        return f"当前文件所属路线「{route}」的剧情：{plot}\n"

    def _get_pov_line(self, filename: str) -> str:
        """档案级主视角提示行；查无对应文件或功能关闭时返回空串（不注入）"""
        if not self.pov_inject or not self.pov_map:
            return ""
        import re as _re
        key = filename if filename in self.pov_map else _re.sub(r"_\d+$", "", filename)
        row = self.pov_map.get(key) or self.pov_map.get("*")
        if not row:
            return ""
        name, gender, note = row
        line = f"本文主视角：{name}（{gender}）" if gender else f"本文主视角：{name}"
        if note:
            line += f"，{note}"
        return line + "\n"

    def _get_grammar_hint(self, input_str: str) -> str:
        """批次原文含使役/授受表现时的一行方向提醒；功能关闭或未命中时返回空串。
        依 povlab 铁律：提示必须极短且不含人称代词，否则会泄漏进译文。"""
        if not self.grammar_hint:
            return ""
        import re as _re
        if _re.search(r"させ|くれ|もらう|もらっ|あげる|あげて|あげた", input_str):
            return "注意：本段含使役或授受表现，动作的方向与被省略的主语需按上下文判断。\n"
        return ""

    def _format_restore_context_line(self, current_tran: CSentense) -> str:
        # 历史上文喂简体：pre_dst 是 opencc 转换后的目标字形（繁体时属模型分布外），
        # 优先用转换前的原始输出；缓存恢复的行没有原始输出，用 tw2sp 反转回简体
        dst = getattr(current_tran, "pre_dst_raw", "")
        if not dst:
            dst = current_tran.pre_dst
            if self.opencc_hist:
                dst = self.opencc_hist.convert(dst)
        dst = dst.replace("\r\n", "\\n").replace("\n", "\\n")
        speaker_name = current_tran.get_speaker_name()
        if speaker_name != "":
            return f"{speaker_name}「{dst}」"
        return f"{dst}"


    def check_degen_in_process(self, cn: str = ""):
        line_count = cn.count("\n") + 1
        if line_count < len(self.JP_LINE_LENS):  # 长度不超当前行直接放行
            if len(cn.split("\n")[-1]) < self.JP_LINE_LENS[line_count - 1]:
                return False
        else:  # 行数超过当前行，某行反复输出的情况
            repeated_str, repeated_count = find_most_repeated_substring(cn)
            if repeated_count > max(self.JP_REPETITION_THRESHOLD_ALL * 2, 12):
                return True

        # 行内反复输出的情况
        last_line = cn.split("\n")[-1]
        repeated_str, repeated_count = find_most_repeated_substring(last_line)
        if repeated_count > max(self.JP_REPETITION_THRESHOLD_LINE * 2, 12):
            return True

        return False


if __name__ == "__main__":
    pass
