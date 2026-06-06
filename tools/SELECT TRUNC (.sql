SELECT TRUNC (
             MONTHS_BETWEEN (SYSDATE,
                             TO_DATE (c.FECHA_NACIMIENTO, 'DD/MM/YYYY'))
           / 12)      age,
       b.cod_linea    msisdn,
       b.DES_PLAN_TARIFARIO Plan_tarifiare,
       b.fecha_alta date_activation
  FROM DWNM.DW_D_PLAN_TARIFARIO a, DWNM.DW_D_LINEA b, dwnm.dw_d_cliente c
WHERE     a.ID_PLAN_TARIFARIO = B.ID_PLAN_TARIFARIO
       AND b.ID_CLIENTE = c.ID_CLIENTE
       AND b.fecha_alta BETWEEN '01/02/2026' AND '28/02/2026'
       AND TRUNC (
                 MONTHS_BETWEEN (SYSDATE,
                                 TO_DATE (c.FECHA_NACIMIENTO, 'DD/MM/YYYY'))
               / 12) BETWEEN 16
                         AND 30
       AND a.COD_PLAN_TARIFARIO IN ('795',
                                    '792',
                                    '793',
                                    '794',
                                    '722',
                                    '728',
                                    '729',
                                    '762',
                                    '764',
                                    '781')