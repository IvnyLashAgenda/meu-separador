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
from pypdf.generic import DictionaryObject, NameObject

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
    # NOVO: comprovante de crédito em conta salário (Bradesco Multipag)
    "funcionário",
    "funcionario",
    "colaborador",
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

    # 1) rótulos explícitos (Favorecido, Beneficiário, Funcionário, Recebedor...)
    for idx, linha in enumerate(linhas):
        baixo = linha.lower()
        for rotulo in ROTULOS:
            pos = baixo.find(rotulo)
            if pos == -1:
                continue
            resto = linha[pos + len(rotulo):].lstrip(" :-.\t")
            m = PADRAO_NOME.match(resto)
            nome = limpar_nome(m.group(1) if m else resto)
            if nome:
                return nome
            # nome nas linhas de baixo
            for prox in linhas[idx + 1: idx + 4]:
                m = PADRAO_NOME.match(prox)
                if m:
                    nome = limpar_nome(m.group(1))
                elif ":" not in prox:
                    nome = limpar_nome(prox)
                else:
                    nome = ""
                if nome:
                    return nome

    # 2) layout do BB: vários campos "Nome ..." -> o último é o destinatário
    nomes = []
    for linha in linhas:
        m = PADRAO_NOME.match(linha)
        if m:
            nome = limpar_nome(m.group(1))
            if nome:
                nomes.append(nome)
    if nomes:
        return nomes[-1]

    return ""


# ---------------------------------------------------------------
# GERAR O PDF DE UMA PÁGINA (leve)
# ---------------------------------------------------------------
def pdf_de_uma_pagina(leitor, indice):
    """Gera o PDF de UMA página levando só os recursos que ela usa.

    Alguns PDFs (como o do Bradesco Multipag com centenas de comprovantes) têm
    todas as páginas apontando para uma lista com TODOS os modelos. Copiar a
    página do jeito normal leva tudo junto: ~13 MB por página, o que enche a
    memória e faz o ZIP não ser salvo completo. Aqui mantemos só o que a
    página realmente desenha (~25 KB por página).
    """
    pagina = leitor.pages[indice]
    try:
        recursos = pagina["/Resources"]
        xobjs = recursos.get("/XObject")
        if xobjs is not None and len(xobjs) > 5:
            conteudo = pagina.get_contents().get_data()
            usados = {
                "/" + n.decode("latin-1")
                for n in re.findall(rb"/([^\s/\[\]()<>]+)\s+Do\b", conteudo)
            }
            enxuto = DictionaryObject()
            for nome in xobjs.keys():
                if nome in usados:
                    enxuto[NameObject(nome)] = xobjs.raw_get(nome)
            novos = DictionaryObject()
            for chave in recursos.keys():
                novos[NameObject(chave)] = recursos.raw_get(chave)
            novos[NameObject("/XObject")] = enxuto
            pagina[NameObject("/Resources")] = novos
    except Exception:
        pass  # se der qualquer problema, segue do jeito antigo

    escritor = PdfWriter()
    escritor.add_page(pagina)
    buf = io.BytesIO()
    escritor.write(buf)
    return buf.getvalue()


# ---------------------------------------------------------------
# OCR (para páginas que são imagem)
# ---------------------------------------------------------------
@st.cache_resource
def carregar_ocr():
    try:
        from rapidocr_onnxruntime import RapidOCR
        return RapidOCR()
    except Exception:
        return None


def ler_pagina_com_ocr(pagina_plumber):
    ocr = carregar_ocr()
    if ocr is None:
        return "", "indisponivel"
    try:
        imagem = pagina_plumber.to_image(resolution=200).original.convert("RGB")
        resultado, _ = ocr(np.array(imagem))
        if not resultado:
            return "", "sem_texto"
        itens = sorted(resultado, key=lambda r: (r[0][0][1], r[0][0][0]))
        linhas, atual, y_ref = [], [], None
        for caixa, texto, _conf in itens:
            y = caixa[0][1]
            if y_ref is None or abs(y - y_ref) <= 15:
                atual.append(texto)
                y_ref = y if y_ref is None else y_ref
            else:
                linhas.append(" ".join(atual))
                atual, y_ref = [texto], y
        if atual:
            linhas.append(" ".join(atual))
        return "\n".join(linhas), "ok"
    except Exception as e:
        return "", f"erro: {e}"


# ---------------------------------------------------------------
# MENU
# ---------------------------------------------------------------
opcao_menu = st.sidebar.radio(
    "Menu",
    ["Separador de Comprovantes", "Controle de Certidões", "Cidades Ganhas (Contratos)"],
)

# ---------------------------------------------------------------
# TELA 1: SEPARADOR DE COMPROVANTES
# ---------------------------------------------------------------
if opcao_menu == "Separador de Comprovantes":
    st.title("📄 Separador de Comprovantes")
    st.write("Envie o PDF com vários comprovantes. Cada página vira um arquivo com o nome do favorecido.")

    arquivo_pdf = st.file_uploader("Selecione o PDF", type=["pdf"])

    if arquivo_pdf is not None and st.button("Separar Comprovantes"):
        dados_pdf = arquivo_pdf.getvalue()
        pdf_recortador = PdfReader(io.BytesIO(dados_pdf))
        total_paginas = len(pdf_recortador.pages)

        barra_progresso = st.progress(0)
        nomes_contagem = {}
        falhas = []
        paginas_ocr = []
        zip_buffer = io.BytesIO()

        with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
            with pdfplumber.open(io.BytesIO(dados_pdf)) as pdf_plumber:
                for i in range(total_paginas):
                    pagina_plumber = pdf_plumber.pages[i]
                    nome_favorecido = ""
                    pagina_texto = ""

                    # 1) pdfplumber
                    try:
                        pagina_texto = pagina_plumber.extract_text() or ""
                        nome_favorecido = buscar_nome_universal(pagina_texto)
                    except Exception:
                        pass

                    # 2) pdfplumber com layout
                    if not nome_favorecido:
                        try:
                            texto_layout = pagina_plumber.extract_text(layout=True) or ""
                            if texto_layout.strip():
                                pagina_texto = pagina_texto or texto_layout
                                nome_favorecido = buscar_nome_universal(texto_layout)
                        except Exception:
                            pass

                    # 3) pypdf
                    if not nome_favorecido:
                        try:
                            txt_pypdf = pdf_recortador.pages[i].extract_text() or ""
                            nome_favorecido = buscar_nome_universal(txt_pypdf)
                        except Exception:
                            pass

                    # 4) ÚLTIMO RECURSO: página que é imagem -> OCR
                    status_ocr = ""
                    if not nome_favorecido:
                        texto_ocr, status_ocr = ler_pagina_com_ocr(pagina_plumber)
                        if texto_ocr.strip():
                            nome_favorecido = buscar_nome_universal(texto_ocr)
                            pagina_texto = pagina_texto + "\n--- TEXTO LIDO POR OCR ---\n" + texto_ocr
                            if nome_favorecido:
                                paginas_ocr.append(i + 1)

                    # DEPURAÇÃO: guarda o texto das páginas não detectadas
                    if not nome_favorecido:
                        falhas.append((
                            i + 1,
                            pagina_texto,
                            len(pagina_plumber.images),
                            len(pagina_plumber.chars),
                            status_ocr,
                        ))
                        nome_favorecido = f"FAVORECIDO_NAO_DETECTADO_PAG_{i+1}"

                    if nome_favorecido in nomes_contagem:
                        nomes_contagem[nome_favorecido] += 1
                        nome_arquivo = f"{nome_favorecido} {nomes_contagem[nome_favorecido]}.pdf"
                    else:
                        nomes_contagem[nome_favorecido] = 1
                        nome_arquivo = f"{nome_favorecido}.pdf"

                    # PDF leve de uma página (corrige PDFs de 13 MB por página)
                    zip_file.writestr(nome_arquivo, pdf_de_uma_pagina(pdf_recortador, i))

                    # libera memória das páginas já processadas
                    try:
                        pagina_plumber.flush_cache()
                    except Exception:
                        pass

                    barra_progresso.progress((i + 1) / total_paginas)

        # guarda o resultado para continuar na tela depois do download
        st.session_state.resultado_zip = zip_buffer.getvalue()
        st.session_state.falhas = falhas
        st.session_state.paginas_ocr = paginas_ocr

    # RESULTADO (fica visível mesmo depois de clicar em baixar)
    if st.session_state.get("resultado_zip"):
        st.success("🎉 Todos os comprovantes foram processados!")
        st.download_button(
            label="📥 Baixar Comprovantes Separados (.ZIP)",
            data=st.session_state.resultado_zip,
            file_name="comprovantes_organizados.zip",
            mime="application/zip",
        )

        paginas_ocr_salvas = st.session_state.get("paginas_ocr", [])
        if paginas_ocr_salvas:
            st.info(
                f"🔎 {len(paginas_ocr_salvas)} página(s) eram imagem e foram lidas por OCR "
                f"(páginas: {', '.join(map(str, paginas_ocr_salvas))}). Confira se os nomes saíram corretos."
            )

        falhas_salvas = st.session_state.get("falhas", [])
        if falhas_salvas:
            st.warning(
                f"⚠️ {len(falhas_salvas)} página(s) sem nome detectado. "
                "Abra cada uma abaixo e copie o texto para ajustar o sistema."
            )
            for pag, txt, n_img, n_chars, status_ocr in falhas_salvas:
                with st.expander(f"Texto lido na página {pag}"):
                    st.write(f"Caracteres de texto na página: **{n_chars}** | Imagens na página: **{n_img}**")
                    if n_chars == 0 and status_ocr == "indisponivel":
                        st.error(
                            "Esta página é uma IMAGEM (sem texto) e o OCR não está instalado. "
                            "Adicione rapidocr-onnxruntime no requirements.txt e reinicie o app."
                        )
                    elif n_chars == 0:
                        st.error("Esta página é uma imagem e o OCR não conseguiu achar o nome (veja o texto lido abaixo).")
                    if txt.strip():
                        st.code(txt, language=None)
                        st.caption("Texto bruto (repr), para ver caracteres escondidos:")
                        st.code(repr(txt[:600]), language=None)

# ---------------------------------------------------------------
# TELA 2: CONTROLE DE CERTIDÕES
# ---------------------------------------------------------------
elif opcao_menu == "Controle de Certidões":
    st.title("📋 Painel de Controle de Certidões")
    st.write("Monitore os prazos de validade das certidões obrigatórias.")

    st.write("### ➕ Cadastrar Nova Certidão")
    nome_cert = st.text_input("Nome / Órgão Emissor")
    link_cert = st.text_input("URL / Link Direto de Acesso")
    venc_cert = st.date_input("Data de Vencimento Oficial", datetime.date.today())

    if st.button("Salvar Certidão no Banco"):
        if nome_cert:
            nova_cert = pd.DataFrame([{"Nome": nome_cert, "Link": link_cert, "Vencimento": venc_cert}])
            st.session_state.certidoes = pd.concat(
                [st.session_state.certidoes, nova_cert], ignore_index=True
            )
            salvar_dados(st.session_state.certidoes, ARQUIVO_CERTIDOES)
            st.success("Certidão salva com sucesso!")
            st.rerun()
        else:
            st.error("Digite o nome da certidão.")

    st.write("---")
    st.write("### 🔍 Certidões Monitoradas")
    if not st.session_state.certidoes.empty:
        st.dataframe(st.session_state.certidoes, use_container_width=True)
    else:
        st.info("Nenhuma certidão cadastrada ainda.")

# ---------------------------------------------------------------
# TELA 3: CIDADES GANHAS (CONTRATOS)
# ---------------------------------------------------------------
elif opcao_menu == "Cidades Ganhas (Contratos)":
    st.title("🏙️ Cidades Ganhas & Gestão de Contratos")
    st.write("Gerencie os contratos ativos por município.")

    st.write("### ➕ Adicionar Novo Contrato")
    cidade_contrato = st.text_input("Cidade")
    num_contrato = st.text_input("Número do Contrato")
    modalidade_contrato = st.selectbox(
        "Modalidade", ["Pregão Eletrônico", "Dispensa", "Concorrência", "Inexigibilidade"]
    )
    status_contrato = st.selectbox("Status Atual", ["Ativo", "Em Execução", "Finalizado", "Suspenso"])

    if st.button("Salvar Contrato"):
        if cidade_contrato and num_contrato:
            novo_contrato = pd.DataFrame(columns=COLUNAS_CONTRATOS)
            novo_contrato.loc[0] = [cidade_contrato, num_contrato, modalidade_contrato, status_contrato]

            st.session_state.contratos = pd.concat(
                [st.session_state.contratos, novo_contrato], ignore_index=True
            )
            salvar_dados(st.session_state.contratos, ARQUIVO_CONTRATOS)
            st.success("Contrato cadastrado com sucesso!")
            st.rerun()
        else:
            st.error("Preencha os campos obrigatórios (Cidade e Contrato).")

    st.write("---")
    st.write("### 📊 Contratos Cadastrados")
    if not st.session_state.contratos.empty:
        st.dataframe(st.session_state.contratos, use_container_width=True)
    else:
        st.info("Nenhum contrato cadastrado ainda.")
