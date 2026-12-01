'''
Demo 访问门禁：校验 URL 查询参数中的令牌
'''
import os

import streamlit as st


def require_access() -> None:
    """
    校验 ?k=<token>，不匹配则终止页面渲染。

    未配置 DEMO_ACCESS_TOKEN 时直接放行，不影响本地开发。
    """
    expected = os.getenv('DEMO_ACCESS_TOKEN')
    if not expected:
        return

    if st.query_params.get('k') != expected:
        st.error('访问受限：此链接需要访问令牌。请在地址末尾附加 ?k=<token>')
        st.stop()
