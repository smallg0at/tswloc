GLOSSARY_FILE = "glossary.csv"
TARGET_LANG = "zh-CN"

import pandas as pd
from google.cloud import translate_v2 as translate
import html
import os
import csv
import re
import sys
import argparse

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

import base64
import os
from google import genai
from google.genai import types
import json
import time

SYSTEM_ROLE = "你是一个精通《模拟火车世界》(Train Sim World) 和德国铁路规程与机车的专业翻译官。"

SYSTEM_RULES = [
    "将输入文本翻译成中文，使用专业铁路用语。",
    "除非原文包含，或部分重度缩写地名如 DIRFT，避免使用括号。",
    "对于班次中的始发终到站部分，使用如下格式：<始发站> → <终到站>。",
    "{ }包裹的内容为占位符，不要翻译但要保留花括号。",
    "站场、避让线、维护设施、货运站等的缩写（如 FLT）需要翻译。",
    "地点名称不保留英文名称；站名中仅货运公司名称保留原文。",
    "Part X 翻译为第 X 部分。",
    "不要添加解释、注释或额外字段。",
    "你本次翻译的 DLC 是：Neckartalbahn: Heidelberg - Neckarelz",
]

STATION_TRANSLATIONS = {
    "Neckartalbahn: Heidelberg - Neckarelz": "内卡河谷铁路：海德堡 — 内卡雷尔茨",
    "Binau": "比瑙",
    "Eberbach": "埃伯巴赫",
    "Eberbach Industry": "埃伯巴赫工业区",
    "Eberbach-Pleutersbach": "埃伯巴赫普洛伊特斯巴赫",
    "Heidelberg": "海德堡",
    "Heidelberg Depot": "海德堡机务段",
    "Heidelberg Gbf": "海德堡货运站",
    "Heidelberg Hbf": "海德堡主火车站",
    "Heidelberg Karlstor": "海德堡卡尔门",
    "Heidelberg Rbf": "海德堡编组站",
    "Heidelberg Schlierbach": "海德堡施利尔巴赫",
    "Heidelberg-Karlstor": "海德堡卡尔门",
    "Heidelberg-Schlierbach": "海德堡施利尔巴赫",
    "Hirschhorn": "希尔施霍恩",
    "Hirschhorn (Neckar)": "希尔施霍恩（内卡）",
    "Lindach": "林达赫",
    "Neckarelz": "内卡雷尔茨",
    "Neckargemuend": "内卡格明德",
    "Neckargemünd": "内卡格明德",
    "Neckargerach": "内卡盖拉赫",
    "Neckarhausen": "内卡豪森",
    "Neckarhausen (b Neckarsteinach)": "内卡豪森（内卡施泰纳赫旁）",
    "Neckarsteinach": "内卡施泰纳赫",
    "Pleutersbach": "普洛伊特斯巴赫",
    "Pleutersbach Industry": "普洛伊特斯巴赫工业区",
    "Schlierbach": "施利尔巴赫",
    "Schoenau": "舍瑙",
    "Schönau": "舍瑙",
    "Zwingenberg": "茨温根贝格",
    "Zwingenberg (Baden)": "茨温根贝格（巴登）",
}

SCENARIO_TRANSLATIONS = {
    "A Steamy Good Time": "汽乐无穷",
    "Afreight": "百鬼夜运",
    "Bahnwork": "铁打杂工",
    "History is Key": "以史为钥",
    "Schon, Schoner, Schonau": "美，更美，美哉舍瑙",
    "Schön, Schöner, Schönau": "美，更美，美哉舍瑙",
    "Schöner, Schöner, Schönau": "更美，更美，美哉舍瑙",
}


def build_system_instruction() -> str:
    rule_lines = "\n".join(f"{idx + 1}. {rule}" for idx, rule in enumerate(SYSTEM_RULES))
    station_lines = "\n".join(
        f"- {source}: {target}" for source, target in STATION_TRANSLATIONS.items()
    )
    scenario_lines = "\n".join(
        f"- {source}: {target}" for source, target in SCENARIO_TRANSLATIONS.items()
    )
    return (
        f"{SYSTEM_ROLE}\n"
        f"任务要求：\n{rule_lines}\n"
        "请在翻译时严格遵守以下站名固定译名：\n"
        f"{station_lines}\n"
        "以及以下场景名称的固定译名：\n"
        f"{scenario_lines}"
    )


SYSTEM_INSTRUCTION = build_system_instruction()


def translate_gemini(input_text: str):
    # Technically replacable with other APIs.
    client = genai.Client(
        api_key=os.environ.get("GEMINI_API_KEY"),
    )

    model = "gemini-4-hydrogen"
    contents = [
        types.Content(
            role="user",
            parts=[
                types.Part.from_text(text=input_text),
            ],
        ),
    ]
    generate_content_config = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=genai.types.Schema(
            type=genai.types.Type.OBJECT,
            properties={
                "output": genai.types.Schema(
                    type=genai.types.Type.ARRAY,
                    items=genai.types.Schema(
                        type=genai.types.Type.STRING,
                    ),
                ),
            },
        ),
        system_instruction=[
            types.Part.from_text(
                text=SYSTEM_INSTRUCTION
            ),
        ],
    )

    result_text = ""
    for chunk in client.models.generate_content_stream(
        model=model,
        contents=contents,
        config=generate_content_config,
    ):
        try:
            result_text += chunk.text
        except Exception as e:
            print(f"Error processing chunk: {e}. Chunk content: {chunk}")
            input("Press Enter to continue...")

    # Process result_text to extract translations
    try:
        result_json = json.loads(result_text)
        translations = result_json.get("output", [])
        print(translations)
        return translations
    except Exception as e:
        print(f"Error parsing JSON: {e}")
        return []


def load_glossary(file_path):
    """Load Glossary: source,target"""
    glossary = {}
    if not os.path.exists(file_path):
        print(f"⚠️ Glossary Not found: {file_path}")
        return glossary

    with open(file_path, mode="r", encoding="utf-8") as f:
        reader = csv.reader(f)
        for row in reader:
            if len(row) >= 2:
                glossary[row[0].strip()] = row[1].strip()

    # Sort by length of source term, descending to match longer terms first
    return dict(sorted(glossary.items(), key=lambda x: len(x[0]), reverse=True))


def apply_glossary(original_text, translated_text, glossary):
    """
    Apply glossary corrections to the translated text.
    """
    if not isinstance(translated_text, str) or not glossary:
        return translated_text

    for en_term, zh_term in glossary.items():
        if original_text.strip().lower() == en_term.lower():
            return zh_term

    # 额外修复占位符
    translated_text = translated_text.replace("{ ", "{").replace(" }", "}")
    return translated_text


def translate_tsw_csv(input_file, output_file, target_lang="zh-CN", auto_continue=False):
    glossary = load_glossary(GLOSSARY_FILE)
    print(f"✅ Glossary Loaded: {len(glossary)} entries")

    print(f"Loading file: {input_file}")
    df = pd.read_csv(input_file)

    # fix nans caused by nones
    df["source"] = df["source"].fillna("None")

    unique_sources = df["source"].unique().tolist()
    print(f"Rows: {len(df)}, Unique entries to translate: {len(unique_sources)}")

    translated_map = {}
    batch_size = 100

    print(f"Starting Google API translation...")
    for i in range(0, len(unique_sources), batch_size):  # testing!
        batch = unique_sources[i : i + batch_size]
        print(f"Translating batch {i//batch_size +1}: {len(batch)} items...")
        batch_text = json.dumps({"input": batch}, ensure_ascii=False)
        result = translate_gemini(batch_text)
        # result is expected to be a list of translations matching batch order
        if isinstance(result, list) and len(result) == len(batch):
            for src, tgt in zip(batch, result):
                corrected = apply_glossary(src, tgt, glossary)
                translated_map[src] = corrected
        else:
            # fallback: assign empty translation (or keep original) and apply glossary if possible
            for src in batch:
                translated_map[src] = apply_glossary(src, "", glossary)
        if i == 0 and not auto_continue:
            if input("First batch done. Continue? (y/n)").lower() != "y":
                print("Translation aborted by user.")
                return
        # rpm=5, wait between batches
        print("Waiting to respect rate limits...")
        time.sleep(0.2)

    # 4. 映射回 Translation 列
    print("Mapping translation results...")
    df["target"] = df["source"].map(translated_map)

    # 5. 保存结果
    df.to_csv(output_file, index=False, encoding="utf-8-sig")
    print(f"🎉 Translation and corrections completed! Saved to: {output_file}")


if __name__ == "__main__":
    # 配置
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "file",
        metavar="FILE",
        help="要翻译的 CSV 文件名（默认在 csv/ 目录下查找），也可给出完整路径",
    )
    parser.add_argument("--yes", "-y", action="store_true", help="Auto continue after first batch")
    args = parser.parse_args()

    auto_continue = args.yes or os.environ.get("AUTO_CONTINUE", "0") == "1"

    if not args.file.strip():
        parser.error("必须提供 FILE")

    file = args.file if os.path.dirname(args.file) else os.path.join("csv", args.file)
    out_file = file.replace(".locres.csv", "_translated.csv")
    config = {
        "input_file": file,
        "output_file": out_file,
        "target_lang": TARGET_LANG,
        "auto_continue": auto_continue,
    }

    translate_tsw_csv(**config)
