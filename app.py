import datetime
import io
import os
import re
import zipfile

import numpy as np
import pandas as pd
import pdfplumber
import streamlit as st
from pypdf import PdfReader, PdfWriter

st.set_page_config(page_title="Meu Separador", page_icon="📄", layout="wide")

# ---------------------------------------------------------------
# ARQUIVOS DE DADOS
# ---------------------------------------------------------------
ARQUIVO_CERTIDOES = "certidoes.csv"
ARQUIVO_CONTRATOS = "contratos.csv"

COLUNAS_CERTIDOES = ["Nome", "Link", "Vencimento"]
COLUNAS_CONTRATOS = ["Cidade", "Contrato", "Modalidade", "Status"]


def carregar_dados(arquivo, colunas):
    if os.path.exists(arquivo):
        try:
            return pd.read_csv(arquivo)
        except Exception:
            pass
    return pd.DataFrame(columns=colunas)


def salvar_dados(df, arquivo):
    df.to_csv(arquivo, index=False)


if "certidoes" not in st.session_state:
    st.session_state.certidoes = carregar_dados(ARQUIVO_CERTIDOES, COLUNAS_CERTIDOES)
if "contratos" not in st.session_state:
    st.session_state.contratos = carregar_dados(ARQUIVO_CONTRATOS, COLUNAS_CONTRATOS)

# ---------------------------------------------------------------
# DETECÇÃO DO NOME DO FAVORECIDO
# ---------------------------------------------------------------
ROTULOS = [
    "nome do favorecido",
    "nome do beneficiário",
    "nome do beneficiario",
    "nome do recebedor",
    "nome do destinatário",
    "nome do destinatario",
    "favorecido",
    "beneficiário",
    "beneficiario",
    "recebedor",
    "destinatário",
    "destinatario",
]

PALAVRAS_DE_CORTE = r"\b(CPF|CNPJ|AG[ÊE]NCIA|BANCO|CONTA|CHAVE|DOCUMENTO|VALOR|DATA)\b"


def limpar_nome(texto):
    texto = re.split(PALAVRAS_DE_CORTE, texto, flags=re.IGNORECASE)[0]
    texto = re.sub(r"[^A-Za-zÀ-ÿ\s]", " ", texto)
    texto = re.sub(r"\s+", " ", texto).strip()
    if len(texto) < 3:
        return ""
    return texto.upper()[:100]


PADRAO_NOME = re.compile(
    r"^\s*nome(?:\s+d[oa]\s+(?:favorecido|benefici[aá]rio|recebedor|destinat[aá]rio|pagador|remetente))?\s*:?\s+(.+)$",
    re.IGNORECASE,
)


def buscar_nome_universal(texto):
    linhas = [l.strip() for l in (texto or "").splitlines() if l.strip()]

    # 1) rótulos explícitos (Favorecido, Beneficiário, Recebedor...)
    for idx, linha in enumerate(linhas):
        baixo = linha.lower()
        for rotulo in ROTULOS:
            pos = baixo.find(rotulo)
            if pos ==
