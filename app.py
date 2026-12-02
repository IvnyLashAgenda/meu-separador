                            except Exception:
                                pass
                        
                        if not nome_favorecido:
                            try:
                                txt_pypdf = pdf_recortador.pages[i].extract_text() or ""
                                nome_favorecido = buscar_nome_universal(txt_pypdf)
                            except:
                                pass
                        
                        # ÚLTIMO RECURSO: página que é imagem -> lê por OCR
                        status_ocr = ""
                        if not nome_favorecido:
                            texto_ocr, status_ocr = ler_pagina_com_ocr(pagina_plumber)
                            if texto_ocr.strip():
                                nome_favorecido = buscar_nome_universal(texto_ocr)
                                pagina_texto = pagina_texto + "\n--- TEXTO LIDO POR OCR ---\n" + texto_ocr
                                if nome_favorecido:
                                    paginas_ocr.append(i + 1)
                        
                        # DEPURAÇÃO: guarda o texto lido das páginas não detectadas
                        if not nome_favorecido:
                            falhas.append((i + 1, pagina_texto, len(pagina_plumber.images), len(pagina_plumber.chars), status_ocr))
                            nome_favorecido = f"FAVORECIDO_NAO_DETECTADO_PAG_{i+1}"
                        
                        if nome_favorecido in nomes_contagem:
                            nomes_contagem[nome_favorecido] += 1
                            nome_arquivo = f"{nome_favorecido} {nomes_contagem[nome_favorecido]}.pdf"
                        else:
                            nomes_contagem[nome_favorecido] = 1
                            nome_arquivo = f"{nome_favorecido}.pdf"
                        
                        escritor = PdfWriter()
                        escritor.add_page(pdf_recortador.pages[i])
                        
                        pdf_pagina_buffer = io.BytesIO()
                        escritor.write(pdf_pagina_buffer)
                        pdf_pagina_buffer.seek(0)
                        
                        zip_file.writestr(nome_arquivo, pdf_pagina_buffer.read())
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
            mime="application/zip"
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
                            "No terminal, rode: pip install rapidocr-onnxruntime  "
                            "e reinicie o app."
                        )
                    elif n_chars == 0:
                        st.error("Esta página é uma imagem e o OCR não conseguiu achar o nome (veja o texto lido abaixo).")
                    if txt.strip():
                        st.code(txt, language=None)
                        st.caption("Texto bruto (repr), para ver caracteres escondidos:")
                        st.code(repr(txt[:600]), language=None)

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
            st.session_state.certidoes = pd.concat([st.session_state.certidoes, nova_cert], ignore_index=True)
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

elif opcao_menu == "Cidades Ganhas (Contratos)":
    st.title("🏙️ Cidades Ganhas & Gestão de Contratos")
    st.write("Gerencie os contratos ativos por município.")
    
    st.write("### ➕ Adicionar Novo Contrato")
    cidade_contrato = st.text_input("Cidade")
    num_contrato = st.text_input("Número do Contrato")
    modalidade_contrato = st.selectbox("Modalidade", ["Pregão Eletrônico", "Dispensa", "Concorrência", "Inexigibilidade"])
    status_contrato = st.selectbox("Status Atual", ["Ativo", "Em Execução", "Finalizado", "Suspenso"])
    
    if st.button("Salvar Contrato"):
        if cidade_contrato and num_contrato:
            # Estrutura simplificada sem chaves aninhadas na declaração direta
            novo_contrato = pd.DataFrame(columns=["Cidade", "Contrato", "Modalidade", "Status"])
            novo_contrato.loc[0] = [cidade_contrato, num_contrato, modalidade_contrato, status_contrato]
            
            st.session_state.contratos = pd.concat([st.session_state.contratos, novo_contrato], ignore_index=True)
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
