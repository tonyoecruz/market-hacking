"""Dedicated CVM runtime engine for opt-in CVM scheduler jobs."""
import os
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

class CVMDatabaseConfigurationError(RuntimeError):
    pass

def create_cvm_engine(access="writer", environ=None):
    """Require dedicated non-owner login and expected group membership.
    Never fall back to DATABASE_URL or expose connection details in errors.
    """
    if access not in ("reader", "writer"):
        raise CVMDatabaseConfigurationError("Invalid CVM access mode")
    env=os.environ if environ is None else environ
    key="CVM_DATABASE_URL" if access=="writer" else "CVM_READ_DATABASE_URL"
    value=env.get(key)
    if not value or value==env.get("DATABASE_URL"):
        raise CVMDatabaseConfigurationError("Dedicated CVM connection required")
    engine=None
    try:
        url=make_url(value)
        if url.get_backend_name()!="postgresql":
            raise ValueError("Unsupported database")
        if url.drivername=="postgresql":
            url=url.set(drivername="postgresql+psycopg2")
        if url.drivername!="postgresql+psycopg2" or not url.host or not url.username:
            raise ValueError("Explicit PostgreSQL host and login required")
        if set(url.query)!={"sslmode","sslrootcert"} or url.query.get("sslmode")!="verify-full":
            raise ValueError("Strict TLS parameters required")
        ca=url.query.get("sslrootcert")
        if not isinstance(ca,str) or not os.path.isabs(ca) or not os.path.isfile(ca):
            raise ValueError("Trusted CA file required")
        engine=create_engine(url,poolclass=NullPool,echo=False,hide_parameters=True,
                             connect_args={"gssencmode":"disable","connect_timeout":10})
        with engine.connect() as conn:
            row=conn.execute(text("""
                SELECT current_user AS role, session_user AS login_role,
                  r.rolsuper,r.rolbypassrls,r.rolcreaterole,r.rolcreatedb,r.rolreplication,
                  pg_has_role(current_user,:expected,'USAGE') AS expected_role,
                  pg_has_role(current_user,:other,'MEMBER') AS other_role,
                  EXISTS (SELECT 1 FROM pg_roles x WHERE
                    (x.rolsuper OR x.rolbypassrls OR x.rolcreaterole OR x.rolcreatedb OR x.rolreplication)
                    AND pg_has_role(current_user,x.oid,'MEMBER')) AS elevated_membership,
                  has_schema_privilege(current_user,'scope3_market_internal','CREATE') AS ddl,
                  has_table_privilege(current_user,'scope3_market_internal.admin_auth_state','SELECT,INSERT,UPDATE,DELETE') AS admin_access,
                  has_table_privilege(current_user,'scope3_market_internal.cvm_fii_monthly_yield_history','UPDATE,DELETE,TRUNCATE') AS history_mutation,
                  EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                    WHERE n.nspname='scope3_market_internal' AND c.relkind='r'
                    AND pg_has_role(current_user,c.relowner,'MEMBER')) AS owns_private
                FROM pg_roles r WHERE r.rolname=current_user
            """),{"expected":"scope3_cvm_"+access,"other":"scope3_cvm_reader" if access=="writer" else "scope3_cvm_writer"}).mappings().one()
            bad=("rolsuper","rolbypassrls","rolcreaterole","rolcreatedb","rolreplication","other_role","elevated_membership","ddl","admin_access","history_mutation","owns_private")
            if row["role"]!=row["login_role"] or not row["expected_role"] or any(row[k] for k in bad):
                raise ValueError("Role rejected")
            forbidden=conn.execute(text("""
                SELECT EXISTS (
                    SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                    WHERE c.relkind IN ('r','p','v','m','f')
                      AND (n.nspname='public' OR (n.nspname='scope3_market_internal'
                        AND c.relname NOT IN ('cvm_fii_latest','cvm_stock_latest','cvm_fii_monthly_yield_history','cvm_checkpoints')))
                      AND has_table_privilege(current_user,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE')
                ) OR has_schema_privilege(current_user,'public','CREATE')
            """)).scalar_one()
            if forbidden:
                raise ValueError("Unexpected application-table or DDL privileges")
            checkpoint=conn.execute(text("""
                SELECT has_table_privilege(current_user,'scope3_market_internal.cvm_checkpoints','SELECT') AS read,
                       has_table_privilege(current_user,'scope3_market_internal.cvm_checkpoints','INSERT') AS insert,
                       has_table_privilege(current_user,'scope3_market_internal.cvm_checkpoints','UPDATE,DELETE,TRUNCATE') AS mutation
            """)).mappings().one()
            if checkpoint["mutation"] or checkpoint["read"]!=(access=="writer") or checkpoint["insert"]!=(access=="writer"):
                raise ValueError("Checkpoint ACL rejected")
            for table in ("cvm_fii_latest","cvm_stock_latest","cvm_fii_monthly_yield_history"):
                fq="scope3_market_internal."+table
                acl=conn.execute(text("""
                    SELECT has_table_privilege(current_user,:t,'SELECT') AS read,
                      has_table_privilege(current_user,:t,'INSERT') AS insert,
                      has_table_privilege(current_user,:t,'UPDATE') AS update,
                      has_table_privilege(current_user,:t,'DELETE,TRUNCATE') AS destructive
                """),{"t":fq}).mappings().one()
                if not acl["read"] or acl["destructive"] or acl["insert"]!=(access=="writer") or acl["update"]!=(access=="writer" and table!="cvm_fii_monthly_yield_history"):
                    raise ValueError("ACL rejected")
        return engine
    except Exception:
        if engine is not None:
            engine.dispose()
        raise CVMDatabaseConfigurationError("Dedicated CVM database identity or permissions not verified") from None
